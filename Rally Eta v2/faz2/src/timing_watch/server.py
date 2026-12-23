"""Loopback-only live HTML dashboard; no browser dependencies or cloud upload."""
from copy import deepcopy
from datetime import datetime
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import json
import os
import secrets
import threading
from urllib.parse import urlparse

from bs4 import BeautifulSoup
from src.scraper.tosfed_sonuc_scraper import TOSFEDSonucScraper
from .comparison import collect_messages, compare, normalize_group, group_stages
from .safari import read_messages

INTERVAL = 30
DEFAULT_URL = 'https://www.tosfedsonuc.org.tr/yaris/224/ralli_etap_sonuclari/'
ASSET = Path(__file__).resolve().parents[2] / 'segment' / 'assets' / 'timing_watch.html'


def validated_config(data):
    parsed = urlparse(str(data.get('url', '')))
    import re
    match = re.fullmatch(r'/yaris/(\d+)/ralli_etap_sonuclari(?:_print)?/?', parsed.path)
    if (parsed.scheme != 'https' or parsed.netloc not in
            ('www.tosfedsonuc.org.tr', 'tosfedsonuc.org.tr', 'sonuc.tosfed.org.tr', 'tosfedsonuc.com')
            or not match):
        raise ValueError('Geçerli bir HTTPS TOSFED yarış sonuç adresi girin.')
    stage = int(data.get('stage', 0))
    if not 1 <= stage <= 100:
        raise ValueError('Etap numarası 1–100 arasında olmalı.')
    group = normalize_group(data.get('group', ''))
    if not group or len(group) > 200:
        raise ValueError('WhatsApp grubunun tam adını girin.')
    stages = group_stages(group)
    if stages and stage not in stages:
        raise ValueError(f'Bu WhatsApp grubu ÖE {", ".join(map(str, sorted(stages)))} için. Seçilen ÖE{stage} ile karşılaştırılamaz.')
    since = datetime.fromisoformat(data.get('since', ''))
    if since.tzinfo is not None:
        raise ValueError('Başlangıç saatini Mac’in yerel saatiyle girin.')
    config = dict(url=f'{parsed.scheme}://{parsed.netloc}/yaris/{match[1]}/ralli_etap_sonuclari/',
                  stage=stage, group=group, since=since.isoformat(timespec='minutes'))
    if data.get('until'):
        until = datetime.fromisoformat(data['until'])
        if until.tzinfo is not None or until.date() != since.date() or until <= since:
            raise ValueError('Bitiş saati aynı gün içinde başlangıçtan sonra olmalı.')
        config['until'] = until.isoformat(timespec='minutes')
    return config


def read_official(config):
    scraper = TOSFEDSonucScraper()
    try:
        response = scraper.session.get(config['url'], params={'etp': config['stage']}, timeout=15,
                                       allow_redirects=False)
        response.raise_for_status()
        if response.is_redirect:
            raise RuntimeError('TOSFED farklı adrese yönlendirdi; yarış adresini kontrol edin.')
        soup = BeautifulSoup(response.content, 'html.parser')
        table = scraper._select_results_table(soup)
        stage = scraper._parse_stage_table(table, allow_empty=True) if table else None
        if not stage or stage['stage_number'] != config['stage']:
            raise RuntimeError('TOSFED seçilen etabın tablosunu henüz yayımlamıyor veya sayfa biçimi değişti.')
        return stage
    finally:
        scraper.session.close()


class Watch:
    def __init__(self, storage, reader=read_messages, official_reader=read_official):
        self.storage = Path(storage)
        self.reader, self.official_reader = reader, official_reader
        self.collector = collect_messages
        self.lock = threading.RLock()
        self.wake = threading.Event()
        self.closed = threading.Event()
        self.generation = 0
        self.config = None
        self.running = False
        self.requested = False
        self.records = {}
        self.results = []
        self.wa_at = self.tosfed_at = None
        self.wa_error = self.tosfed_error = ''
        self.storage_error = ''
        self.ignored = 0
        self.stage_name = ''

    def configure(self, config, automatic=True):
        config = validated_config(config)
        with self.lock:
            self.generation += 1
            self.config = config
            self.records = {}
            self.results = []
            self.wa_at = self.tosfed_at = None
            self.wa_error = self.tosfed_error = self.storage_error = ''
            self.stage_name = ''
            self.ignored = 0
            path = self.cache_path()
            if path.exists():
                try:
                    saved = json.loads(path.read_text())
                    if saved.get('config') == config:
                        self.records = saved['records']
                except (OSError, ValueError, KeyError):
                    self.storage_error = 'Önceki yerel kayıt okunamadı; görünen mesajlar yeniden toplanacak.'
            self.running = automatic
            self.requested = True
        self.wake.set()

    def request_refresh(self):
        with self.lock:
            if self.config:
                self.requested = True
        self.wake.set()

    def cache_path(self):
        key = sha256(json.dumps(self.config, sort_keys=True).encode()).hexdigest()[:24]
        return self.storage / (key + '.json')

    def pause(self):
        with self.lock:
            self.running = False
            self.requested = False
            self.generation += 1

    def close(self):
        self.pause()
        self.closed.set()
        self.wake.set()

    def save(self):
        try:
            self.storage.mkdir(mode=0o700, parents=True, exist_ok=True)
            path = self.cache_path()
            temporary = path.with_suffix('.tmp')
            with open(temporary, 'w', encoding='utf-8', opener=lambda p, flags: os.open(p, flags, 0o600)) as handle:
                json.dump(dict(config=self.config, records=self.records), handle, ensure_ascii=False)
            temporary.replace(path)
            self.storage_error = ''
        except OSError:
            self.storage_error = 'Yerel kayıt yazılamadı; mevcut dereceler yalnızca bellekte tutuluyor.'

    def cycle(self):
        with self.lock:
            if not (self.running or self.requested) or not self.config:
                return
            config, generation = deepcopy(self.config), self.generation
            manual_request = self.requested
            self.requested = False
        messages = stage = None
        wa_error = tos_error = ''
        try:
            messages = self.reader(config['group'])
            if normalize_group(messages.get('group')) != config['group']:
                raise RuntimeError('Açık WhatsApp grubu seçiminizle eşleşmiyor.')
        except Exception as exc:
            wa_error = str(exc)
        wa_at = datetime.now().isoformat(timespec='seconds')
        try:
            stage = self.official_reader(config)
            if stage['stage_number'] != config['stage']:
                raise RuntimeError('TOSFED etabı seçiminizle eşleşmiyor.')
        except Exception as exc:
            tos_error = str(exc)
        tos_at = datetime.now().isoformat(timespec='seconds')
        with self.lock:
            if generation != self.generation or (not self.running and not manual_request):
                return  # A completed request may belong to the previous stage.
            self.wa_error, self.tosfed_error = wa_error, tos_error
            if messages is not None and not wa_error:
                valid_cars = None
                if stage is not None and not tos_error:
                    valid_cars = [result.get('car_number') for result in stage.get('results', [])]
                    allowed = {int(str(car).strip().lstrip('#')) for car in valid_cars
                               if str(car).strip().lstrip('#').isdigit()}
                    if allowed:
                        self.records = {
                            identity: record for identity, record in self.records.items()
                            if int(record.get('car', 0)) in allowed
                        }
                self.records, self.ignored = self.collector(
                    self.records, messages.get('messages', []), datetime.fromisoformat(config['since']),
                    valid_cars=valid_cars,
                    until=datetime.fromisoformat(config['until']) if config.get('until') else None)
                if not messages.get('messages'):
                    self.wa_error = 'Okunabilir metin mesajı görünmüyor. Gruptaki derece mesajlarına kaydırın.'
                elif self.ignored == len(messages['messages']):
                    self.wa_error = 'Mesaj tarihleri veya kimlikleri okunamadı; yanlış eşleşmeyi önlemek için bu mesajlar alınmadı.'
                else:
                    self.wa_at = wa_at
                self.save()
            if stage is not None and not tos_error:
                self.results = deepcopy(stage['results'])
                self.stage_name = stage['stage_name']
                self.tosfed_at = tos_at

    def snapshot(self):
        with self.lock:
            return dict(config=deepcopy(self.config), running=self.running,
                        rows=compare(self.records, self.results), wa_at=self.wa_at,
                        tos_at=self.tosfed_at, wa_error=self.wa_error,
                        tos_error=self.tosfed_error, storage_error=self.storage_error,
                        ignored=self.ignored, stage_name=self.stage_name, interval=INTERVAL)

    def run(self):
        while not self.closed.is_set():
            self.wake.clear()
            self.cycle()
            self.wake.wait(INTERVAL)


def make_server(watch, port=8765):
    token = secrets.token_urlsafe(32)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def allowed(self):
            host = self.headers.get('Host', '')
            return host in (f'127.0.0.1:{self.server.server_port}', f'localhost:{self.server.server_port}')

        def send(self, status, body, content_type='application/json; charset=utf-8'):
            body = body.encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'nonce-" + token + "'; style-src 'self' 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if not self.allowed():
                return self.send(403, '{}')
            if self.path == '/':
                return self.send(200, ASSET.read_text().replace('__TOKEN__', token), 'text/html; charset=utf-8')
            if self.path == '/api/state' and secrets.compare_digest(self.headers.get('X-Watch-Token', ''), token):
                return self.send(200, json.dumps(watch.snapshot(), ensure_ascii=False))
            self.send(404, '{}')

        def do_POST(self):
            if not self.allowed() or not secrets.compare_digest(self.headers.get('X-Watch-Token', ''), token):
                return self.send(403, '{}')
            try:
                length = int(self.headers.get('Content-Length', '0'))
                if not 0 < length <= 4096:
                    raise ValueError('İstek boyutu geçersiz.')
                data = json.loads(self.rfile.read(length))
                if self.path == '/api/start':
                    watch.configure(data)
                elif self.path == '/api/pause':
                    watch.pause()
                elif self.path == '/api/refresh':
                    watch.request_refresh()
                else:
                    return self.send(404, '{}')
                self.send(200, '{"ok":true}')
            except (ValueError, TypeError, AttributeError) as exc:
                self.send(400, json.dumps({'error': str(exc)}, ensure_ascii=False))

    server = ThreadingHTTPServer(('127.0.0.1', port), Handler)
    server.daemon_threads = True
    return server


def main():
    import argparse
    parser = argparse.ArgumentParser(description='Safari WhatsApp / TOSFED canlı derece kontrolü')
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--storage', type=Path, default=Path('.timing-watch'))
    args = parser.parse_args()
    watch = Watch(args.storage)
    server = make_server(watch, args.port)
    thread = threading.Thread(target=watch.run, daemon=True)
    thread.start()
    print(f'Canlı derece kontrolü: http://127.0.0.1:{server.server_port}', flush=True)
    print('Safari’de derece grubunu açık tutun. Durdurmak için Control+C.', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        watch.closed.set()
        watch.wake.set()
        server.server_close()


if __name__ == '__main__':
    main()
