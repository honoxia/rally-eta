"""Timing comparison inside the existing app; no second server or port."""
import atexit
from datetime import datetime, time
from pathlib import Path
import sys
import threading

import pandas as pd
import streamlit as st

from shared.ui_components import render_page_header
from shared.race_selection import race_picker, retain_widgets
from src.scraper.tosfed_sonuc_scraper import TOSFEDSonucScraper
from src.timing_watch.server import DEFAULT_URL, Watch
from src.timing_watch.safari import read_messages
from src.timing_watch.comparison import collect_messages, group_stages


STATUS_LABELS = {
    'ok': '🟢 Dereceler OK',
    'different': '🔴 Fark var',
    'conflict': '🔴 WhatsApp çelişkisi',
    'tosfed_wait': '🟡 TOSFED’de bekleniyor',
    'tosfed_status': '🟡 TOSFED durumunu kontrol et',
    'whatsapp_wait': '⚪ WhatsApp bekleniyor',
}


@st.cache_resource(show_spinner=False)
def get_watch():
    # Reader v2 supports manual refreshes; no second server or automatic start.
    root = Path(__file__).resolve().parents[4]
    watch = Watch(root / '.timing-watch')
    worker = threading.Thread(target=watch.run, daemon=True, name='rally-timing-reader')
    worker.start()
    atexit.register(watch.close)
    return watch


def fetch_stage_options(url):
    """Read the complete stage list for the selected TOSFED rally."""
    scraper = TOSFEDSonucScraper()
    try:
        snapshot = scraper.fetch_live_snapshot(url)
    finally:
        scraper.session.close()
    options = {}
    for stage in snapshot.get('stages', []):
        try:
            number = int(stage.get('stage_number', 0))
        except (TypeError, ValueError):
            continue
        if number < 1:
            continue
        options[number] = stage.get('stage_name') or f'SS{number}'
    if not options:
        raise RuntimeError('TOSFED yarışında okunabilir etap listesi bulunamadı.')
    return [{'number': number, 'name': options[number]} for number in sorted(options)]


@retain_widgets('timing_group', 'timing_stage', 'timing_date', 'timing_since', 'timing_until', 'timing_auto')
def render():
    render_page_header(
        'Derece Kontrolü',
        'WhatsApp finiş derecelerini TOSFED ile karşılaştırın. Veriler yalnızca isteğinizle güncellenir.',
        badge='Canlı Kontrol', eyebrow='WhatsApp / TOSFED',
    )
    if sys.platform != 'darwin':
        st.info('Safari okuyucusu Mac üzerinde çalışır. Yarış takibi ve tahmin ekranlarını kullanmaya devam edebilirsiniz.')
        return
    watch = get_watch()
    # Refresh the adapter after a code update without discarding cached results.
    with watch.lock:
        watch.reader = read_messages
        watch.collector = collect_messages
        # Streamlit keeps the resource (including records) across module reloads.
        # Refresh its method bindings so the worker uses the updated adapters.
        watch.cycle = Watch.cycle.__get__(watch, type(watch))
        watch.configure = Watch.configure.__get__(watch, type(watch))
    config = watch.snapshot()['config'] or {}
    since = datetime.fromisoformat(config['since']) if config else datetime.combine(datetime.now().date(), time())
    url = race_picker('timing_picker', 'timing_url',
                      config.get('url', st.session_state.get('race_watch_url') or
                                 st.session_state.get('selected_race_url') or DEFAULT_URL))
    catalog_url = st.session_state.get('timing_stage_catalog_url')
    stages = st.session_state.get('timing_stage_catalog', []) if catalog_url == url else []
    if st.button('Yarışın etaplarını getir', key='timing_stage_load'):
        try:
            stages = fetch_stage_options(url)
            st.session_state['timing_stage_catalog'] = stages
            st.session_state['timing_stage_catalog_url'] = url
            st.session_state.pop('timing_stage_catalog_error', None)
            current_stage = int(st.session_state.get('timing_stage', config.get('stage', stages[0]['number'])))
            if current_stage not in {item['number'] for item in stages}:
                st.session_state['timing_stage'] = stages[0]['number']
        except (RuntimeError, ValueError, TypeError) as exc:
            st.session_state['timing_stage_catalog_error'] = str(exc)
            stages = []
    if st.session_state.get('timing_stage_catalog_error'):
        st.warning(f"Etap listesi: {st.session_state['timing_stage_catalog_error']}")
    if stages:
        st.caption(f'{len(stages)} etap bulundu. WhatsApp karşılaştırması için birini seçin.')
    with st.form('timing_form'):
        group = st.text_input('WhatsApp grubunun tam adı',
                              value=config.get('group', 'ÖE1/4 PO Maxima Neticeler'), key='timing_group')
        columns = st.columns(3)
        if stages:
            stage_numbers = [item['number'] for item in stages]
            current_stage = int(st.session_state.get('timing_stage',
                                                        config.get('stage', st.session_state.get('race_watch_stage') or stage_numbers[0])))
            if current_stage not in stage_numbers:
                current_stage = stage_numbers[0]
            st.session_state['timing_stage'] = current_stage
            stage = columns[0].selectbox(
                'Etap', stage_numbers, index=stage_numbers.index(current_stage), key='timing_stage',
                format_func=lambda number: next(
                    f"SS{item['number']} · {item['name']}" for item in stages if item['number'] == number
                ),
            )
        else:
            stage = columns[0].number_input('Etap numarası', min_value=1, max_value=100,
                value=int(config.get('stage', st.session_state.get('race_watch_stage') or 1)), key='timing_stage')
            columns[0].caption('Etap listesini görmek için önce “Yarışın etaplarını getir” düğmesine basın.')
        date = columns[1].date_input('Mesaj tarihi', value=since.date(), key='timing_date')
        start_time = columns[2].time_input('Bu saatten sonraki mesajlar', value=since.time(), key='timing_since')
        end_time = st.time_input('Bitiş saati (isteğe bağlı)',
                                value=datetime.fromisoformat(config['until']).time() if config.get('until') else None,
                                key='timing_until')
        st.caption('Ortak gruplarda yalnızca seçtiğiniz etabın mesaj aralığını girin. Başlangıç dahil, bitiş hariçtir; bitiş boşsa gün sonuna kadar okunur.')
        automatic = st.checkbox('Otomatik karşılaştırmayı aç (isteğe bağlı)', value=False, key='timing_auto')
        submitted = st.form_submit_button('Takibi başlat / değişiklikleri uygula', type='primary')
    if submitted:
        try:
            watch.configure(dict(url=url, group=group, stage=stage,
                                 since=datetime.combine(date, start_time).isoformat(timespec='minutes'),
                                 until=datetime.combine(date, end_time).isoformat(timespec='minutes') if end_time else None),
                            automatic=automatic)
        except (ValueError, TypeError) as exc:
            st.error(str(exc))
    _render_status(watch)
    with st.expander('Safari kurulumu ve okuma kapsamı'):
        st.markdown('''Safari → **Ayarlar → Geliştirici → Apple Events’ten JavaScript’e İzin Ver** açık olmalı.
Geliştirici bölümü görünmüyorsa **İleri Düzey → web geliştiricileri için özellikleri göster** seçeneğini açın.

Safari’de seçilen WhatsApp grubu açık ve en altta kalsın. Yalnızca yüklenmiş **metin mesajları** okunur;
fotoğraflar ve start saatleri derece sayılmaz. Geçmiş mesajlar için ilgili mesajlara kaydırıp
**Şimdi kontrol et** düğmesine basın, ardından grubun en altına dönün.

`15, 10:01.7`, `2 numara 5:46,5` ve `Stop 35-4.11.7` gibi finiş mesajları okunur.

Aynı araç için farklı dereceler varsa çelişki gösterilir. Düzenlenen mesajlar yeniden görüldüğünde
güncellenir. Seçili TOSFED etabında bulunmayan araç numaraları hakem hatası kabul edilip alınmaz;
farklı dereceler otomatik seçilmez. Silinen veya yüklenmemiş mesajlar otomatik geri alınamaz.
Dereceler bu Mac’te saklanır.
Mesaj gönderilmez, resmî sonuçlar değiştirilmez. Mac uyanık ve ana uygulama açık kalmalı.
Ana uygulama yeniden başlatıldığında takibi bu sayfadan tekrar başlatın.''')


@st.fragment(run_every='2s')
@retain_widgets('timing_problems')
def _render_status(watch):
    state = watch.snapshot()
    actions = st.columns(2)
    if actions[0].button('Duraklat', disabled=not state['running'], key='timing_pause'):
        watch.pause()
        state = watch.snapshot()
    if actions[1].button('Şimdi kontrol et', disabled=not state['config'], key='timing_refresh'):
        watch.request_refresh()
    if not state['config']:
        st.info('Grup ve etabı seçip takibi başlatın. Ayrı bir program açmanız gerekmez.')
        return
    config = state['config']
    st.subheader(state['stage_name'] or f"ÖE{config['stage']}")
    interval = f"{config['since'].replace('T', ' ')} — {config['until'][11:]}" if config.get('until') else f"{config['since'].replace('T', ' ')} sonrasındaki mesajlar"
    st.caption(f"Etkin karşılaştırma: ÖE{config['stage']} · {config['group']} · {interval}")
    if len(group_stages(config['group'])) > 1 and not config.get('until'):
        st.warning('Bu grup birden fazla etap için kullanılıyor. Mesajlarda etap bilgisi olmadığından saat aralığıyla ayrılır. Önceki etabı karşılaştırırken bitiş saatini de girin; aksi halde iki etabın dereceleri karışabilir.')
    for label, key in [('WhatsApp', 'wa_error'), ('TOSFED', 'tos_error'), ('Yerel kayıt', 'storage_error')]:
        if state[key]:
            st.warning(f'{label}: {state[key]}')
    old = any(value and (datetime.now() - datetime.fromisoformat(value)).total_seconds() > 90
              for value in (state['wa_at'], state['tos_at']))
    if not state['running']:
        st.info('Otomatik takip kapalı / duraklatıldı. Tablo sabit kalır; güncellemek için Şimdi kontrol et’e basın.')
    elif old:
        st.warning('Son başarılı okuma 90 saniyeden eski. Aşağıdaki dereceler güncel olmayabilir.')
    elif state['wa_error'] or state['tos_error'] or not state['wa_at'] or not state['tos_at']:
        st.info('Bağlantı / ilk okuma bekleniyor. Kaynaklar yaklaşık 30 saniyede bir kontrol edilir.')
    else:
        st.success('Canlı kontrol açık · Kaynaklar yaklaşık 30 saniyede bir kontrol ediliyor.')
    if state['ignored']:
        st.caption(f"{state['ignored']} mesaj, tarih/kimlik veya seçili etap araç listesi kontrolünden geçmediği için dışarıda bırakıldı.")
    wa_time = state['wa_at'].replace('T', ' ') if state['wa_at'] else '—'
    tos_time = state['tos_at'].replace('T', ' ') if state['tos_at'] else '—'
    st.caption(f'Son başarılı okuma · WhatsApp: {wa_time} · TOSFED: {tos_time}')
    rows = state['rows']
    counters = st.columns(4)
    for column, label, statuses in zip(counters,
            ['Dereceler OK', 'Fark / çelişki', 'TOSFED bekleniyor / durum', 'WhatsApp bekleniyor'],
            [('ok',), ('different', 'conflict'), ('tosfed_wait', 'tosfed_status'), ('whatsapp_wait',)]):
        column.metric(label, sum(row['status'] in statuses for row in rows))
    problems_only = st.checkbox('Yalnızca farkları ve bekleyenleri göster', key='timing_problems')
    data = []
    for row in rows:
        if problems_only and row['status'] == 'ok':
            continue
        delta = row['difference_ms']
        data.append({'Araç': f"#{row['car']}", 'Pilot': row['driver'] or '—',
                     'WhatsApp': row['whatsapp'] or '—', 'TOSFED': row['official'] or '—',
                     'Fark (sn)': f'{delta / 1000:+.3f}' if delta is not None else '—',
                     'Durum': STATUS_LABELS[row['status']]})
    if data:
        st.dataframe(pd.DataFrame(data), hide_index=True, use_container_width=True)
    else:
        st.info('Bu filtrede derece yok.' if rows else 'Henüz karşılaştırılacak derece yok.')
