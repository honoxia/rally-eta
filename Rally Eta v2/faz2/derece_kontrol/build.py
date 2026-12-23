"""derece_kontrol.js dosyasından yer imi kurulum sayfasını üretir.

Kullanım:  python build.py   →   Derece Kontrol Kurulum.html
"""
from html import escape
from pathlib import Path
from urllib.parse import quote
import re

HERE = Path(__file__).resolve().parent
SOURCE = HERE / 'derece_kontrol.js'
TARGET = HERE / 'Derece Kontrol Kurulum.html'


def compact(code):
    # Yalnızca satır başı boşluklarını ve tam satır yorumlarını at; dizgelere dokunma.
    lines = []
    for line in code.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith('//'):
            continue
        lines.append(stripped)
    return '\n'.join(lines)


def bookmarklet(code):
    return 'javascript:' + quote(compact(code), safe="()*!'_.~-;,/?:@&=+$")


PAGE = '''<!doctype html>
<html lang="tr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Derece Kontrol Kurulum v__VERSION__</title>
<style>
:root{--bg:#f4f6f8;--card:#fff;--ink:#14212b;--muted:#5d6f7c;--line:#dbe3e9;--accent:#0f5b85;--accent-ink:#fff}
@media (prefers-color-scheme:dark){:root{--bg:#0f161c;--card:#17212a;--ink:#e3ebf1;--muted:#93a6b4;--line:#2a3a46;--accent:#4aa8de;--accent-ink:#06131c}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.55 system-ui,-apple-system,"Segoe UI",sans-serif}
main{max-width:760px;margin:0 auto;padding:32px 16px}h1{margin:0 0 4px;font-size:28px}.lead{color:var(--muted);margin:0 0 24px}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:20px;margin-bottom:16px}
h2{font-size:18px;margin:0 0 10px}ol{margin:0;padding-left:22px}li{margin:6px 0}
.bm{display:inline-block;margin:12px 0;padding:12px 20px;border-radius:10px;background:var(--accent);color:var(--accent-ink);font-weight:700;text-decoration:none;cursor:grab}
kbd{border:1px solid var(--line);border-radius:5px;padding:1px 6px;font-size:13px;background:var(--bg)}
textarea{width:100%;height:90px;font:12px ui-monospace,Menlo,monospace;border:1px solid var(--line);border-radius:8px;padding:8px;background:var(--bg);color:var(--ink)}
button{font:inherit;border:1px solid var(--line);background:var(--card);color:var(--ink);border-radius:8px;padding:6px 14px;cursor:pointer}
.muted{color:var(--muted);font-size:14px}
</style></head><body><main>
<h1>⏱ Derece Kontrol <small style="font-size:15px;color:var(--muted)">v__VERSION__</small></h1>
<p class="lead">TOSFED sonuç sayfasını, start listesi + tüm etap dereceleri + “q” kontrol işaretli tek bir tabloya çevirir.</p>

<div class="card"><h2>1. Yer imini ekle (bir kez)</h2>
<ol>
<li>Yer imleri çubuğunu göster: <kbd>⌘</kbd>+<kbd>Shift</kbd>+<kbd>B</kbd> (Windows: <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>B</kbd>).</li>
<li>Aşağıdaki düğmeyi tutup yer imleri çubuğuna sürükle:<br>
<a class="bm" href="__BOOKMARKLET__" onclick="alert('Bu düğmeyi yer imleri çubuğuna sürükleyin. Sonra TOSFED yarış sayfasında tıklayın.');return false;">⏱ Derece Kontrol v__VERSION__</a></li>
</ol>
<p class="muted">Sürükleme olmuyorsa (iPad, Safari): herhangi bir sayfayı yer imlerine ekle, sonra o yer imini düzenleyip adresine aşağıdaki kodu yapıştır.</p>
<textarea id="code" readonly>__BOOKMARKLET_TEXT__</textarea>
<button id="copy">Kodu kopyala</button> <span class="muted" id="copied"></span>
</div>

<div class="card"><h2>2. Yarış günü</h2>
<ol>
<li>TOSFED’de yarışın sonuç sayfasını aç, ör. <span class="muted">tosfedsonuc.org.tr/yaris/240/ralli_etap_sonuclari/</span></li>
<li>Yer imleri çubuğundaki <b>⏱ Derece Kontrol</b>’e tıkla. Sayfa kontrol tablosuna dönüşür; start listesi ve tüm etaplar otomatik gelir, her 60 sn’de güncellenir.</li>
<li>Üstteki etap başlığına tıklayıp etabı seç. Hakemin WhatsApp’tan gönderdiği dereceyi sağdaki kutuya yaz (ör. <b>15 10:01.7</b>) ya da mesajları toplu yapıştır → aynıysa ✓, farklıysa ✗ olur.</li>
<li><b>K</b> sütununa tıklamak Excel’deki “q” gibi ✓ koyar. TOSFED derece sonradan değişirse hücre turuncu “!” olur.</li>
<li><b>Derece</b> hücresine tıklayıp elle derece (ör. 8:47.2) veya DNF yazabilirsin; Enter alttaki araca, Tab sonraki etaba geçer. Site çalışmazsa bu dereceler kullanılır (✎). TOSFED’deki dereceden farklıysa kırmızı ≠ çıkar.</li>
<li>Süper ralli süreleri (R işaretli + DNS/DNF listesinde) TOSFED’den otomatik alınır ve <b>SR</b> olarak işaretlenir; elle düzeltme gerekmez. 2. gün başlayınca 1. günün etapları hemen yeniden okunur.</li>
<li>Sayfayı yenilersen tekrar yer imine tıkla; işaretler bu tarayıcıda kalır.</li>
</ol>
</div>

<div class="card"><h2>3. Site çökerse: çevrimdışı yedek</h2>
<ol>
<li>Yarış boyunca ara ara üstteki <b>Yedek indir</b>’e bas (30 dakikadır yedek alınmadıysa düğme mavi olur ve “Yedek alınmadı / Son yedek … dk önce” kırmızı yazar). İnen <b>Derece-Kontrol-Yedek-….html</b> dosyası tek başına çalışır.</li>
<li>Site çökerse en son yedek dosyasına çift tıkla. İnternet gerekmez; tablo, start listesi, dereceler, işaretlerin ve elle girdiklerin gelir. Elle derece girmeye ve “q” koymaya devam edebilirsin.</li>
<li>Site geri gelince yedek dosyasında yine <b>Yedek indir</b>’e bas (girdiklerin bu yeni dosyaya yazılır). Sonra TOSFED’de aracı aç, <b>Yedekten al</b> ile o yeni dosyayı seç: elle girilen dereceler, işaretler ve cezalar aktarılır.</li>
</ol>
<p class="muted">Yedek dosyasını USB belleğe veya başka bilgisayara kopyalayıp orada da açabilirsin. Telefonda dosya önizlemesi betik çalıştırmadığı için bilgisayarda açman gerekir.</p>
<p class="muted">Veriler yalnızca TOSFED’den okunur ve bu tarayıcıda saklanır; hiçbir yere gönderilmez. TOSFED sayfa yapısını değiştirirse aracın güncellenmesi gerekir.</p>
</div>
<script>
document.getElementById('copy').onclick = async () => {
  const box = document.getElementById('code');
  try { await navigator.clipboard.writeText(box.value); } catch (e) { box.select(); document.execCommand('copy'); }
  document.getElementById('copied').textContent = 'Kopyalandı';
};
</script>
</main></body></html>
'''


def main():
    source = SOURCE.read_text(encoding='utf-8')
    version = re.search(r"const VERSION = '([^']+)'", source)[1]
    link = bookmarklet(source)
    html = (PAGE.replace('__BOOKMARKLET__', escape(link, quote=True)).replace('__BOOKMARKLET_TEXT__', escape(link))
            .replace('__VERSION__', version))
    TARGET.write_text(html, encoding='utf-8')
    print(f'{TARGET.name} yazıldı – v{version} ({len(link):,} karakterlik yer imi)')


if __name__ == '__main__':
    main()
