# Rally Result Prediction

Stage result and notional time prediction system.

This folder contains the active Rally Result Prediction application workspace.

Rally Result Prediction is a desktop-oriented Streamlit application for rally stage result and notional time support during red-flag scenarios. It combines the existing ML-based prediction flow with operational tools used on rally day.

## Current Scope

- ML-based stage prediction workflow
- Live prediction screen for red-flag scenarios
- In-app `Manuel Hesap` module for steward-side manual calculation
- TOSFED scraping and database tools
- KML and stage geometry management
- Training, settings, reports, and portable Windows build workflow

## Live Race Dashboard

The default Operation Mode view is `Canlı Yarış`. Use `TOSFED’den yarış seç`
to fetch the current season or an archive year, choose a race, and explicitly
apply it with `Yarışı aç / verileri getir`. Pasting a results URL also works.
Data stays fixed by default. `Şimdi Yenile` refreshes it once; enabling
`Otomatik güncelle` opts into checks every 60 seconds while this page is open.
Race, stage, view and update preferences survive navigation between the race
dashboard and WhatsApp comparison. A failed new-race load preserves the previous
race and table. Changing a draft selection never replaces the loaded results.
Choose an `Etap` to see its actual times, km-based estimates, percentage-based
estimates and baseline estimates in one table. `Şimdi Yenile` checks immediately;
the toggle controls optional automatic updates. CSV export contains the selected stage.

Rows default to the selected leg's published start-list order. Use `Sıralama` to
switch to numeric door-number order; missing start lists fall back to door numbers.
Sorting also applies to CSV exports and does not fetch results or recalculate times.

Assigned super-rally stage results are shown separately and excluded
from driver references, same-class bests and live baseline momentum. This is a
per-result filter: unmarked valid results for the same driver remain eligible.
An R badge alone means restart: a numeric finish remains eligible unless the
driver is also on that stage's DNS/DNF list. R plus same-stage DNS/DNF, or an
explicit SR badge, identifies an assigned time. A later real finish for a
restarted driver remains visible and usable; another stage's retirement does
not invalidate it.

For SS1, optionally enable `SS1 için sonraki etaplardan geriye dönük hesapla`.
This uses up to six of the earliest eligible later stages for km and percentage
estimates, requiring a real same-class finish in SS1. Super-rally and nonfinish
times stay excluded. The table identifies retrospective estimates and lists the
reference stages; the CSV filename includes `geriye_donuk`. The toggle is off by
default, resets for a new race, and recalculates only the loaded snapshot when
changed. Other stages continue to use earlier results only.

Unstarted stages and waiting entrants remain visible. Missing references or
same-class finishes are shown as waiting for data, never as zero times. Baseline
estimates are not labeled ML. These are rolling estimates using currently known
results, not frozen pre-stage predictions. Updates do not save official decisions
or prediction-log rows. The existing `Tek Pilot / Karar` view remains available
for explicitly recording an official choice. If a refresh fails, the last
successful table stays visible with a warning.

### Baz Tahmin

`Baz Tahmin` is the fastest same-class rival's real time on the stage times the
driver's expected ratio. That ratio blends earlier rallies (adjusted to the surface
once) with this rally's previous stages. It works from the driver's first stage and
stays empty until a rival has finished. Assigned super-rally times are never part of
a driver's history. The history comes from the local database, which is not in git:
copy `data/raw/rally_results.db` to each computer.

## Manual Calculator

The `Manuel Hesap` module is designed for fast in-app fallback calculations without opening Excel.

- Works with raw class input entered by the user
- Does not auto-normalize classes inside the manual module
- Does not create general-best fallback conversions
- Calculates two methods side by side:
  - `Km Bazli`
  - `Yuzde Bazli`
- Can show detailed calculation steps for steward review

## Folder Layout

```text
faz2/
|-- segment/               Custom Streamlit pages and shared UI
|-- src/                   Prediction, data, and domain logic
|-- tests/                 Unit and integration tests
|-- data/                  Runtime database and generated data
|-- models/                Local model artifacts
|-- reports/               Prediction outputs and exports
|-- kml-kmz/               KML / KMZ files used in stage workflows
|-- build_portable.py      Portable EXE build script
|-- launcher.py            PyInstaller launcher entrypoint
|-- streamlit_app.py       Local Streamlit entrypoint
`-- RallyETA_v2.spec       PyInstaller spec
```

## Run Locally

```bash
cd "Rally Eta v2/faz2"
python -m venv .venv
.venv\Scripts\activate
pip install -r ..\..\requirements.txt
streamlit run streamlit_app.py
```

Then open `http://localhost:8501`.

## Build Portable EXE

```bash
cd "Rally Eta v2/faz2"
python build_portable.py
```

Build output:

- `dist/RallyETA_v2.exe`
- `dist/README.txt`
- `dist/data/`
- `dist/models/`
- `dist/reports/`
- `dist/logs/`

For distribution, send the entire `dist/` folder, not only the `.exe`.

## Tests

```bash
cd "Rally Eta v2/faz2"
python -m unittest discover -s tests -v
```

Recommended targeted checks:

```bash
python -m unittest tests.test_manual_calculator -v
python -m unittest tests.test_build_runtime -v
```

## Notes

- The portable build is Windows-oriented.
- The app starts a local Streamlit server on port `8501`.
- Legacy v1.2 is preserved separately at the repository tag `v1.2.0`.
## Safari WhatsApp / TOSFED canlı derece kontrolü

Ana uygulamada `http://localhost:8501` adresini açıp sol menüden
**WhatsApp / TOSFED Derece Kontrolü** sayfasını seçin. Ayrı bir program veya
ikinci adres açmanız gerekmez. Okuyucu ana uygulama içinde çalışır; tahminler
ve diğer sayfalara geçerken takip sürer. Tek yerel okuyucu uygulama sürecindeki
sekmeler arasında paylaşılır. Canlı yarış ekranındaki URL ve etap ilk açılışta
forma aktarılır. Bu sayfada da TOSFED listesinden yarış seçilebilir. Yarış, grup,
etap ve tarih seçimleri sayfa geçişinde korunur; iki ekran birbirinin yüklü yarışını
değiştirmez. **Takibi başlat** varsayılan olarak tek kontrol yapar; veri sabit kalır.
**Şimdi kontrol et** bir kontrol daha yapar. **Otomatik karşılaştırmayı aç**
seçilip form uygulandığında sürekli takip etkinleşir.

Safari'de WhatsApp Web ve takip edilecek grup açık olmalıdır. Safari ayarlarında
web geliştirici özelliklerini gösterip **Geliştirici → Apple Events'ten
JavaScript'e İzin Ver** seçeneğini açın. macOS otomasyon izni sorarsa Safari
erişimini onaylayın. Bu ayar yerel uygulamaların Safari sayfalarında JavaScript
çalıştırmasına izin verir; okuyucu yalnızca adı seçilen sohbetin yüklü metin
mesajlarını okur, mesaj göndermez veya sohbet değiştirmez.

Ekranda yarış URL'sini seçip **Yarışın etaplarını getir** düğmesine basın. Uygulama
yarıştaki tüm etapları `SS1 · ...`, `SS2 · ...` biçiminde listeler; karşılaştırılacak
etabı buradan seçin. Ardından grubun tam adını ve mesajların başlangıç tarih/saatini
seçip **Takibi başlat** düğmesine basın. ÖE1/4 gibi ortak gruplarda ÖE4'e geçerken
başlangıç saatini ÖE4'ün başlangıcına alın. Önceki etabın saatini kullanmak iki etabın
derecelerini karıştırabilir. Önceki etabı incelerken **Bitiş saati** alanına sonraki
etabın mesajlarının başladığı saati girin: başlangıç dahil, bitiş hariç tutulur.
Bitiş boşsa seçilen günün kalan mesajları alınır. Grup adında açıkça belirtilen
etaplarla seçim uyuşmazsa (örneğin ÖE7-10 grubuyla ÖE11) takip değişikliği reddedilir;
mevcut takip korunur. Saatler Mac'in yerel saatidir;
yalnızca seçilen tarihin mesajları alınır. Otomatik karşılaştırma açıkken kaynaklar
yaklaşık 30 saniyelik aralıklarla kontrol edilir; ekran kendiliğinden yenilenir. Mac uyanık ve ana
uygulama çalışır kalmalıdır. **Duraklat** yalnızca derece kontrolünü durdurur;
yarış tahminlerini etkilemez. Ana uygulama yeniden açıldığında takibi ekrandan
başlatın. Safari okuyucusu macOS gerektirir; diğer ekranlar Windows'ta kullanılabilir.

Desteklenen metin örnekleri: `15, 10:01.7`, `Stop 15 10.01,7`, `15 10:01:7`,
`4, 8;54,0`, `2 numara 5:46,5`, `2 nolu 5:46,5`, `Stop 35-4.11.7`.
Start mesajları, saatler, fotoğraflar ve belirsiz tarih biçimleri derece sayılmaz.
Araç numarası seçili TOSFED etabının start listesinde yoksa hakem gönderimi olarak
alınmaz. Süreler tam milisaniye olarak karşılaştırılır, tolerans veya yuvarlama
uygulanmaz. Farklı mesajlarda aynı araç için farklı
dereceler varsa **WhatsApp çelişkisi** gösterilir; otomatik olarak birisi seçilmez.

**Okuma kapsamı:** yalnızca WhatsApp'ın tarayıcıya yüklediği mesajlar okunabilir.
Geçmiş mesajları almak için WhatsApp'ta ilgili mesajlara kaydırıp **Şimdi kontrol
et** düğmesine basın, sonra grubun en altına dönün. Yeni mesajlar için grup açık
ve en altta kalmalıdır. Düzenlenen mesajlar yeniden görüldüğünde güncellenir;
silinen veya yüklenmemiş mesajları geri çekmek mümkün değildir. Bağlantı hatası
son tabloyu korur, ancak uyarı ve son başarılı kontrol saatini gösterir.

Önbellek repo kökündeki `.timing-watch/` dizininde tutulur ve Git tarafından yok
sayılır. Yalnızca grup/yarış/etap seçimi, hash'lenmiş mesaj kimliği, araç, derece
ve zaman saklanır; gönderen adı ve ham mesaj saklanmaz. Her grup/yarış/etap/zaman
penceresi ayrı kayıttır. Resmî TOSFED sonuçlarına yazma yapmaz.

İsteğe bağlı bağımsız HTML sürümü: repo kökünden
`.venv/bin/python scripts/watch_whatsapp.py` ile `127.0.0.1:8765` üzerinde
çalıştırılabilir. Ana uygulamaya entegre kullanımda bu komut gerekmez; iki
okuyucuyu aynı anda çalıştırmayın. Bağımsız sunucu yalnızca yerel bağlantı kabul
eder ve kontrol isteklerini oturuma özel anahtarla korur.
