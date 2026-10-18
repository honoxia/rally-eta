// Derece Kontrol: TOSFED sonuç sitesinde yer imiyle çalışan etap derece kontrol tablosu.
// Siteye CORS izni olmadan erişmenin tek yolu sayfanın kendi adresinde çalışmaktır;
// bu yüzden araç açık TOSFED sayfasının yerine kendi arayüzünü yazar.
// Aynı kod, indirilen çevrimdışı yedek dosyasında da çalışır: yedek dosyası
// window.__DK_SNAPSHOT__ ile verileri ve app.toString() ile bu kodu taşır.
(function app() {
'use strict';

const SNAP = window.__DK_SNAPSHOT__ || null;
const OFFLINE = !!SNAP;
const match = OFFLINE ? null : location.pathname.match(/^\/yaris\/(\d+)(?:\/|$)/);
if (!OFFLINE && !match) {
  alert('Derece Kontrol: Önce TOSFED sonuç sitesinde yarışın sayfasını açın\n(ör. tosfedsonuc.org.tr/yaris/240/ralli_etap_sonuclari/), sonra yer imine tekrar tıklayın.');
  return;
}
const RALLY = OFFLINE ? String(SNAP.rally) : match[1];
const BASE = OFFLINE ? '' : `${location.origin}/yaris/${RALLY}/`;
// Her yedek dosyası kendi kayıt alanını kullanır; eski bir yedeği açmak yenisini bozmaz.
const KEY = OFFLINE ? `derece-kontrol-yedek:${RALLY}:${SNAP.id}:` : `derece-kontrol:${RALLY}:`;
const AUTO_SECONDS = 60;
const FULL_EVERY = 3;
// Dağıtılan her değişiklikte artırılır; üst çubukta ve yer iminin adında görünür.
const VERSION = '1.0';
const BACKUP_WARN_MIN = 30;

// TOSFED etap sayfası kendini her dakika yeniden yüklüyor; o zamanlayıcıları durdur.
if (!OFFLINE) {
  const lastTimer = setTimeout(() => {}, 0);
  for (let id = 0; id <= lastTimer; id++) { clearTimeout(id); clearInterval(id); }
}

const seed = (name, fallback) => (OFFLINE && SNAP[name] !== undefined ? SNAP[name] : fallback);
const load = (name, fallback) => {
  try { const raw = localStorage.getItem(KEY + name); return raw ? JSON.parse(raw) : seed(name, fallback); } catch (e) { return seed(name, fallback); }
};
const save = (name, value) => {
  if (['manual', 'marks', 'pen'].includes(name)) S.changedAt = new Date().toISOString();
  try { localStorage.setItem(KEY + name, JSON.stringify(value)); } catch (e) { /* özel pencere: yalnızca bu oturum */ }
};
// Bazı tarayıcılar dosyadan açılan sayfada kayıt tutmaz; o zaman kullanıcı uyarılır.
const STORAGE_OK = (() => {
  try { localStorage.setItem(KEY + 'probe', '1'); localStorage.removeItem(KEY + 'probe'); return true; } catch (e) { return false; }
})();

const S = {
  meta: load('meta', null),       // {name, stages:[{n,name,km}], days:[{d,first,last}]}
  start: load('start', {}),       // gün -> [{order,car,team,pilot,copilot,model,cls,champ,time}]
  res: load('res', {}),           // etap -> {rows:{car:{pos,ms,raw,restart,pilot,copilot,cls}}, out:{car:{type,reason}}, overall:{car:ms}}
  marks: load('marks', {}),       // "etap:araç" -> {wa: ms, q: ms}
  pen: load('pen', {}),           // "gün:araç" -> ms
  manual: load('manual', {}),     // "etap:araç" -> ms | "DNF"  (siteye yedek, elle girilen)
  ui: Object.assign({day: 1, stage: null, tab: 'stage', only: false, auto: true, lines: 'both', panel: true}, load('ui', {})),
  busy: false, errors: [], at: load('at', null), cycle: 0, log: [],
  backupAt: load('backupAt', null), changedAt: null,
};

// ---------- zaman ----------
function parseMs(text) {
  const m = String(text || '').trim().match(/^(?:(\d{1,2})[:.])?(\d{1,3})[:.]([0-5]\d)[:.,](\d{1,3})$/);
  if (!m) return null;
  return ((+(m[1] || 0)) * 3600 + (+m[2]) * 60 + (+m[3])) * 1000 + +m[4].padEnd(3, '0');
}
function fmt(ms) {
  if (ms == null) return '';
  const neg = ms < 0; ms = Math.abs(ms);
  const h = Math.floor(ms / 3600000), m = Math.floor(ms / 60000) % 60, s = Math.floor(ms / 1000) % 60, f = ms % 1000;
  const frac = f % 100 === 0 ? String(f / 100) : String(f).padStart(3, '0').replace(/0+$/, '');
  const body = h ? `${h}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}` : `${m}:${String(s).padStart(2, '0')}`;
  return (neg ? '-' : '') + body + '.' + frac;
}
const gap = ms => (ms == null ? '' : ms === 0 ? '—' : '+' + fmt(ms));
// İşaretli fark, her zaman dakika:saniye.salise: "+0:04.6", "−1:02.8".
const diffText = ms => (ms === 0 ? '±0:00.0' : (ms < 0 ? '−' : '+') + fmt(Math.abs(ms)));
// Tablodaki sırayla (start sırası) her aracın, üstündeki derecesi olan araca farkı.
// Excel'deki "öndekine fark" sütununun (J = H satır − H üst satır) karşılığı.
function prevDiffs(items) {
  const out = new Map();
  let prev = null;
  for (const x of items) {
    if (x.ms == null) continue;
    if (prev != null) out.set(x.car, x.ms - prev);
    prev = x.ms;
  }
  return out;
}
// Gün sırası (Sıra sütunu) için zamana göre sıralama.
function positions(items) {
  const sorted = items.filter(x => x.ms != null).sort((a, b) => a.ms - b.ms);
  return new Map(sorted.map((x, i) => [x.car, i + 1]));
}
function parsePenalty(text) {
  text = String(text || '').trim().replace(',', '.');
  if (!text) return null;
  const clock = text.match(/^(\d{1,3}):([0-5]?\d)(?:\.(\d{1,3}))?$/);
  if (clock) return (+clock[1] * 60 + +clock[2]) * 1000 + +(clock[3] || '0').padEnd(3, '0');
  return /^\d+(\.\d+)?$/.test(text) ? Math.round(parseFloat(text) * 1000) : NaN;
}

// Hakem mesajı: "15, 10:01.7", "2 numara 5:46,5", "Stop 35-4.11.7".
// WhatsApp'tan kopyalanan "[10:21, 17.10.2026] Ad: ..." öneki atılır.
function parseFinish(line) {
  let text = String(line || '').replace(/^\s*\[[^\]]*\]\s*[^:]{1,60}:\s*/, '').trim();
  text = text.replace(/(\d);(\d{2}[,:]\d{1,3}\s*$)/, '$1:$2');
  const m = text.match(/^(?:(?:stop|finiş|finis)\s+)?#?(\d{1,3})(?:\s*[,;=\-]\s*|\s+(?:(?:numara|numaralı|nolu|no\.?|no\s*lu)\s+)?)(\d{1,3}[:.][0-5]\d[:.,]\d{1,3})\s*$/i);
  if (!m || +m[1] < 1) return null;
  return {car: +m[1], value: parseMs(m[2])};
}

// Hakem yarış dışı bildirimi: "12 DNF", "DNF 12", "#12 - dns kaza", "RET 7".
function parseRetirement(line) {
  const text = String(line || '').replace(/^\s*\[[^\]]*\]\s*[^:]{1,60}:\s*/, '').trim();
  const m = text.match(/^(?:(?:no\.?|araç)\s*)?#?(\d{1,3})\s*[,;:=\-]?\s*(DNF|DNS|DSQ|RET)\b/i) ||
    text.match(/^(DNF|DNS|DSQ|RET)\s*[,;:=\-]?\s*#?(\d{1,3})\b/i);
  if (!m) return null;
  const [car, type] = /^\d/.test(m[1]) ? [m[1], m[2]] : [m[2], m[1]];
  return +car >= 1 ? {car: +car, value: OUT_TYPES[type.toUpperCase()]} : null;
}

// ---------- TOSFED okuma ----------
async function getDoc(url) {
  const response = await fetch(url, {credentials: 'same-origin', cache: 'no-store'});
  if (!response.ok) throw new Error(`${response.status} – ${url.replace(location.origin, '')}`);
  return new DOMParser().parseFromString(await response.text(), 'text/html');
}
function texts(el) {
  const out = [];
  const walker = el.ownerDocument.createTreeWalker(el, NodeFilter.SHOW_TEXT);
  while (walker.nextNode()) {
    const value = walker.currentNode.nodeValue.replace(/\s+/g, ' ').trim();
    if (value) out.push(value);
  }
  return out;
}
const cellsOf = tr => [...tr.children].filter(c => c.tagName === 'TD' || c.tagName === 'TH');
const carNo = text => { const m = String(text).match(/\d+/); return m ? +m[0] : null; };

async function loadMeta() {
  const doc = await getDoc(BASE + 'ralli_etap_sonuclari/');
  const numbers = [...new Set([...doc.querySelectorAll('a[id]')]
    .map(a => (a.id.match(/^et(\d+)$/) || [])[1]).filter(Boolean).map(Number))].sort((a, b) => a - b);
  const links = [...doc.querySelectorAll('a[href]')].map(a => a.getAttribute('href'));
  const starts = [];
  for (const href of links) {
    const m = href.match(/\/yaris\/\d+\/(\d+)\/startlist_ralli_gun(\d+)_print\/?/);
    if (m) starts.push({d: +m[2], first: +m[1], url: new URL(href, location.origin).href});
  }
  const uniq = [...new Map(starts.map(s => [s.d, s])).values()].sort((a, b) => a.d - b.d);
  if (!numbers.length) throw new Error('Yarışın etap listesi okunamadı. Sayfa biçimi değişmiş olabilir.');
  const max = numbers[numbers.length - 1];
  let days = uniq.map((s, i) => ({d: s.d, first: s.first, last: i + 1 < uniq.length ? uniq[i + 1].first - 1 : max, url: s.url}));
  if (!days.length) days = [{d: 1, first: numbers[0], last: max, url: null}];
  const old = S.meta ? Object.fromEntries(S.meta.stages.map(s => [s.n, s])) : {};
  return {
    name: (S.meta && S.meta.name) || '',
    stages: numbers.map(n => old[n] || {n, name: '', km: 0}),
    days,
  };
}

function parseStartList(doc) {
  const table = doc.querySelector('table');
  if (!table) return [];
  const list = [];
  for (const tr of table.querySelectorAll('tr')) {
    const c = cellsOf(tr);
    if (c.length < 8) continue;
    const car = carNo(texts(c[1]).join(''));
    if (car == null || /sıra/i.test(texts(c[0]).join(''))) continue;
    const crew = texts(c[3]);
    const sira = carNo(texts(c[0]).join(''));
    list.push({
      order: sira > 0 ? sira : list.length + 1, car, team: texts(c[2]).join(' '),
      pilot: crew[0] || '', copilot: crew[1] || '', model: texts(c[5]).join(' '),
      cls: texts(c[6]).join(' '), champ: texts(c[7]).join(' '), time: c[8] ? texts(c[8]).join(' ') : '',
    });
  }
  return list;
}

function parseStage(doc, n) {
  const tables = [...doc.querySelectorAll('table')];
  const stageTable = tables.find(t => /(ÖE|SS)\s*-?\s*\d+/i.test(t.querySelector('tr')?.textContent || ''));
  if (!stageTable) return null;
  const header = stageTable.querySelector('tr').textContent.replace(/\s+/g, ' ').trim();
  const h = header.match(/(?:ÖE|SS)\s*-?\s*(\d+)\s*-?\s*(.*?)\s*-?\s*([\d.,]+)\s*km/i);
  const number = h ? +h[1] : carNo(header);
  if (number !== n) return null; // yayımlanmamış etap ilk etaba yönlenebilir
  const info = {name: h ? h[2].replace(/\s*-\s*$/, '') : header, km: h ? parseFloat(h[3].replace(',', '.')) : 0};
  const rows = {};
  for (const tr of stageTable.querySelectorAll('tr')) {
    const c = cellsOf(tr);
    if (c.length < 7) continue;
    const car = carNo(texts(c[1]).join(''));
    if (car == null) continue;
    const timeParts = texts(c[6]);
    const raw = timeParts.find(t => /^\d/.test(t)) || timeParts[0] || '';
    const crew = texts(c[2]);
    rows[car] = {
      pos: texts(c[0]).join(''), ms: parseMs(raw), raw,
      restart: [c[0], c[1], c[6]].some(cell => texts(cell).includes('R')),
      pilot: crew[0] || '', copilot: crew[1] || '', cls: texts(c[4]).join(''),
    };
  }
  const overall = {};
  const overallTable = tables.find(t => /Genel Klasman/i.test(t.querySelector('tr')?.textContent || ''));
  if (overallTable) {
    for (const tr of overallTable.querySelectorAll('tr')) {
      const c = cellsOf(tr);
      if (c.length < 7) continue;
      const car = carNo(texts(c[1]).join(''));
      const ms = parseMs(texts(c[6])[0]);
      if (car != null && ms != null) overall[car] = ms;
    }
  }
  const out = {};
  for (const li of doc.querySelectorAll('li')) {
    if (li.children.length) continue;
    const head = li.textContent.replace(/\s+/g, ' ').trim().match(/^(DNS|DNF|DSQ)\s*-\s*(?:ÖE|SS)\s*-?\s*(\d+)$/i);
    if (!head || +head[2] !== n) continue;
    let sibling = li.nextElementSibling;
    while (sibling && !(sibling.children.length === 0 && /^(DNS|DNF|DSQ)\s*-/i.test(sibling.textContent.trim()))) {
      const inner = sibling.querySelector('ul');
      if (inner) {
        const parts = [...inner.children].map(x => texts(x).join(' '));
        const car = carNo(parts[0] || '');
        if (car != null) out[car] = {type: head[1].toUpperCase(), reason: parts[2] || '', crew: parts[1] || ''};
      }
      sibling = sibling.nextElementSibling;
    }
  }
  const title = (doc.title || '').split(' - Neticeler - ')[1];
  return {info, rows, overall, out, title: title ? title.trim() : ''};
}

async function pool(items, size, task) {
  const queue = [...items];
  await Promise.all(Array.from({length: Math.min(size, queue.length)}, async () => {
    while (queue.length) await task(queue.shift());
  }));
}

function dayOf(n) {
  const day = (S.meta?.days || []).find(d => n >= d.first && n <= d.last);
  return day ? day.d : 1;
}
const dayStages = d => (S.meta?.stages || []).filter(s => dayOf(s.n) === d);
const hasResults = n => S.res[n] && Object.keys(S.res[n].rows).length > 0;
const manualOf = (n, car) => S.manual[`${n}:${car}`] ?? null;
const hasManual = n => Object.keys(S.manual).some(k => k.startsWith(`${n}:`));
// TOSFED tablosu ya da elle girilmiş derece varsa etap "başlamış" sayılır.
const stageHasData = n => hasResults(n) || hasManual(n);
// Toplamlarda kullanılan süre: TOSFED varsa o, yoksa elle girilen.
function timeOf(n, car) {
  const r = S.res[n];
  const row = r && r.rows[car];
  if (row && row.ms != null) return row.ms;
  if (row || (r && r.out[car])) return null;
  const m = manualOf(n, car);
  return typeof m === 'number' ? m : null;
}

function roster(d) {
  let list = S.start[d] && S.start[d].length ? S.start[d] : null;
  if (!list) {
    for (let x = d - 1; x >= 1 && !list; x--) if (S.start[x] && S.start[x].length) list = S.start[x];
  }
  list = (list || []).map(e => ({...e}));
  const known = new Set(list.map(e => e.car));
  const extra = new Set();
  for (const s of dayStages(d)) {
    const r = S.res[s.n];
    if (!r) continue;
    for (const car of [...Object.keys(r.rows), ...Object.keys(r.out)].map(Number)) if (!known.has(car)) extra.add(car);
  }
  for (const car of [...extra].sort((a, b) => a - b)) {
    const info = carInfo(car);
    list.push({order: '', car, pilot: info.pilot, copilot: info.copilot, cls: info.cls, extra: true});
  }
  return list;
}
function carInfo(car) {
  for (const d of Object.keys(S.start)) {
    const e = (S.start[d] || []).find(x => x.car === car);
    if (e) return e;
  }
  for (const n of Object.keys(S.res)) {
    const row = S.res[n].rows[car];
    if (row) return row;
  }
  return {pilot: '', copilot: '', cls: ''};
}

function stageDone(n) {
  const r = S.res[n];
  if (!r || !Object.keys(r.rows).length) return false;
  return roster(dayOf(n)).every(e => r.rows[e.car] || r.out[e.car]);
}

async function refresh(full) {
  if (OFFLINE) { renderAll(); return; }
  if (S.busy) return;
  S.busy = true; S.errors = [];
  renderStatus();
  if (!S.meta) renderGrid();
  try {
    if (full || !S.meta) {
      S.meta = await loadMeta();
      await pool(S.meta.days.filter(d => d.url), 2, async day => {
        try {
          const list = parseStartList(await getDoc(day.url));
          if (list.length) S.start[day.d] = list;
        } catch (e) { S.errors.push(`${day.d}. gün start listesi: ${e.message}`); }
      });
      save('start', S.start);
    }
    const hadResults = new Set(S.meta.stages.filter(s => hasResults(s.n)).map(s => s.n));
    const news = [];
    const targets = S.meta.stages.filter(s => full || !stageDone(s.n));
    await pool(targets, 3, async stage => {
      try {
        const parsed = parseStage(await getDoc(`${BASE}ralli_etap_sonuclari_print/?etp=${stage.n}`), stage.n);
        if (!parsed) {
          if (!hasResults(stage.n)) S.res[stage.n] = {rows: {}, overall: {}, out: {}};
          return;
        }
        if (parsed.info.name) Object.assign(stage, parsed.info);
        if (parsed.title) S.meta.name = parsed.title;
        // Geçici boş yanıt, daha önce okunmuş dereceleri silmesin.
        if (!Object.keys(parsed.rows).length && hasResults(stage.n)) {
          S.errors.push(`ÖE${stage.n}: TOSFED boş tablo döndürdü, önceki dereceler korunuyor.`);
          return;
        }
        const before = hadResults.has(stage.n) ? S.res[stage.n] : null;
        if (before) {
          for (const [car, row] of Object.entries(parsed.rows)) {
            if (row.restart && parsed.out[car] && before.rows[car]?.ms !== row.ms) news.push(`ÖE${stage.n} #${car} süper ralli süresi ${fmt(row.ms)} TOSFED’den alındı`);
          }
        }
        S.res[stage.n] = {rows: parsed.rows, overall: parsed.overall, out: parsed.out};
      } catch (e) { S.errors.push(`ÖE${stage.n}: ${e.message}`); }
    });
    // Yeni gün başladığında önceki günün etaplarına süper ralli süreleri yazılır:
    // o anda tüm etapları ve start listelerini hemen yeniden çek.
    const started = S.meta.days.filter(d => d.d > 1 && dayStages(d.d).some(s => hasResults(s.n)) &&
      !dayStages(d.d).some(s => hadResults.has(s.n)));
    if (!full && started.length) {
      S.log.unshift({cls: 'info', text: `${started[0].d}. gün başladı – önceki günün süper ralli süreleri yeniden okunuyor`});
      S.again = true;
    }
    S.log = news.map(text => ({cls: 'info', text})).concat(S.log).slice(0, 80);
    S.at = new Date().toISOString();
    save('meta', S.meta); save('res', S.res); save('at', S.at);
    if (!S.meta.days.some(d => d.d === S.ui.day)) S.ui.day = S.meta.days[0].d;
    if (S.ui.stage == null || !S.meta.stages.some(s => s.n === S.ui.stage)) S.ui.stage = defaultStage(S.ui.day);
  } catch (e) {
    S.errors.push(e.message);
  } finally {
    S.busy = false;
    renderAll();
    if (S.again) { S.again = false; refresh(true); }
  }
}
function defaultStage(d) {
  const list = dayStages(d);
  const withData = list.filter(s => stageHasData(s.n));
  return (withData[withData.length - 1] || list[0] || {}).n ?? null;
}

// ---------- kontrol durumu ----------
// Resmî değer: derece (ms) ya da yarış dışı durumu ("DNF"/"DNS"/"DSQ").
// Hakem değeri (wa) ve "q" ile işaretlenen değer (q) aynı biçimde saklanır.
const showValue = v => (typeof v === 'number' ? fmt(v) : String(v ?? ''));
const OUT_TYPES = {DNF: 'DNF', DNS: 'DNS', DSQ: 'DSQ', RET: 'DNF'};

function outOf(n, car) {
  const r = S.res[n];
  if (!r) return null;
  const row = r.rows[car];
  if (r.out[car]) return r.out[car];
  return row && row.ms == null ? {type: (row.raw || '?').toUpperCase(), reason: ''} : null;
}
function previousStage(n) {
  const list = S.meta?.stages || [];
  const i = list.findIndex(s => s.n === n);
  return i > 0 ? list[i - 1].n : null;
}
function status(n, car) {
  const r = S.res[n];
  const row = r && r.rows[car];
  const tosTime = row && row.ms != null ? row.ms : null;
  const tosOut = tosTime == null ? outOf(n, car) : null;
  const tosfed = tosTime != null ? tosTime : tosOut ? tosOut.type : null;
  // Elle girilen değer yalnızca TOSFED'de kayıt yokken kullanılır (site yedeği).
  const man = manualOf(n, car);
  const official = tosfed != null ? tosfed : man;
  const fromManual = tosfed == null && man != null;
  const t = typeof official === 'number' ? official : null;
  const out = t == null ? (tosOut || (fromManual ? {type: man, reason: 'elle girildi'} : null)) : null;
  const mark = S.marks[`${n}:${car}`] || {};
  const prev = previousStage(n);
  // Önceki etapta da yarış dışıysa bu tekrar eden kayıttır; yeniden kontrol istenmez.
  const prevOut = prev != null && (outOf(prev, car) || typeof manualOf(prev, car) === 'string');
  const carry = out && prev != null && stageHasData(prev) && !!prevOut;
  // Restart kuralında araç hem DNS/DNF listesinde olup hem de R işaretli süre alabilir.
  const listed = r && r.out[car] ? r.out[car] : null;
  const same = v => v === official || (typeof v === 'string' && listed != null && listed.type === v);
  const base = {t, out, listed, official, tosfed, man, fromManual, carry, wa: mark.wa ?? null, q: mark.q ?? null, restart: row && row.restart};
  // Süper ralli: R işaretli süre + aynı etapta DNS/DNF listesinde. Organizasyonun atadığı
  // süre olduğundan otomatik kabul edilir; yalnızca hakem farklı bir süre bildirdiyse uyarılır.
  if (tosTime != null && row.restart && listed) {
    return {...base, sr: true, s: typeof mark.wa === 'number' && mark.wa !== tosTime ? 'diff' : 'sr'};
  }
  if (man != null && tosfed != null && !same(man)) return {...base, s: 'mdiff'};
  if (mark.q != null) return {...base, s: same(mark.q) ? 'okm' : 'changed'};
  if (mark.wa != null) {
    if (official == null) return {...base, s: 'wait'};
    return {...base, s: same(mark.wa) ? 'ok' : 'diff'};
  }
  if (out) return {...base, s: carry ? 'out' : 'todo'};
  if (t != null) return {...base, s: 'todo'};
  return {...base, s: 'none'};
}
const CHECKED = new Set(['ok', 'okm', 'sr']);
const LABEL = {
  mdiff: 'Elle girdiğin derece TOSFED ile farklı',
  ok: 'Hakem bildirimiyle aynı', okm: 'Kontrol edildi (q)', changed: 'Kontrolden sonra TOSFED kaydı değişti',
  diff: 'Hakem bildirimi farklı', wait: 'Hakem bildirimi girildi, TOSFED bekleniyor', todo: 'Kontrol edilmedi',
  out: 'Önceki etaptan beri yarış dışı', sr: 'Süper ralli süresi – TOSFED’den otomatik alındı', none: '',
};
const SYMBOL = {mdiff: '≠', ok: '✓', okm: '✓', sr: 'SR', changed: '!', diff: '✗', wait: '…', todo: '', out: '', none: ''};

function toggle(n, car) {
  const key = `${n}:${car}`;
  const st = status(n, car);
  if (st.s === 'sr' || st.s === 'mdiff') return;
  const mark = {...(S.marks[key] || {})};
  if (st.s === 'ok') { delete mark.wa; delete mark.q; }
  else if (st.s === 'okm') { delete mark.q; }
  else if (st.s === 'wait') { delete mark.wa; }
  else if (st.official != null) { mark.q = st.official; }
  else return;
  if (mark.wa == null && mark.q == null) delete S.marks[key]; else S.marks[key] = mark;
  save('marks', S.marks);
  renderGrid(); renderPanel();
}

// ---------- elle derece girişi ----------
let editing = null;
function parseManual(text) {
  text = String(text || '').trim().toUpperCase();
  if (!text) return {value: null};
  if (OUT_TYPES[text]) return {value: OUT_TYPES[text]};
  // "8:47" gibi ondalıksız girişleri de kabul et.
  if (/^\d{1,3}[:.][0-5]\d$/.test(text)) text += '.0';
  const ms = parseMs(text.replace(/\s+/g, ''));
  return ms == null ? null : {value: ms};
}
function commitEdit(n, car, text) {
  const parsed = parseManual(text);
  if (!parsed) return false;
  const key = `${n}:${car}`;
  if (parsed.value == null) delete S.manual[key]; else S.manual[key] = parsed.value;
  save('manual', S.manual);
  return true;
}
function closeEdit() {
  // Açık hücreyi kaydet; geçersiz yazı kaydedilmez, eski değer kalır.
  if (!editing) return;
  const {n, car, input} = editing;
  editing = null;
  commitEdit(n, car, input.value);
}
function startEdit(n, car) {
  closeEdit();
  renderGrid(); renderPanel();
  const td = $('grid').querySelector(`td[data-e="${n}:${car}"]`);
  if (!td) return;
  const st = status(n, car);
  td.innerHTML = `<input class="cell-in" value="${esc(st.man != null ? showValue(st.man) : '')}" placeholder="${esc(st.tosfed != null ? showValue(st.tosfed) : 'd:ss.s')}">`;
  const input = td.querySelector('input');
  editing = {n, car, input};
  input.focus(); input.select();
  const finish = move => {
    if (!commitEdit(n, car, input.value)) { input.classList.add('bad'); input.title = 'Örnek: 8:47.2 veya DNF'; return; }
    editing = null;
    renderGrid(); renderPanel();
    if (move) moveEdit(n, car, move);
  };
  input.onkeydown = e => {
    if (e.key === 'Enter') { e.preventDefault(); finish(e.shiftKey ? 'up' : 'down'); }
    else if (e.key === 'Tab') { e.preventDefault(); finish(e.shiftKey ? 'left' : 'right'); }
    else if (e.key === 'Escape') { editing = null; renderGrid(); }
  };
  input.onblur = () => {
    if (!editing || editing.input !== input) return;
    closeEdit();
    renderGrid(); renderPanel();
  };
}
function moveEdit(n, car, dir) {
  const rows = [...$('grid').querySelectorAll('tbody tr[data-car]')].map(tr => +tr.dataset.car);
  const stages = dayStages(S.ui.day).map(s => s.n);
  let i = rows.indexOf(car), j = stages.indexOf(n);
  if (dir === 'down') i++; else if (dir === 'up') i--; else if (dir === 'right') j++; else j--;
  if (i < 0 || i >= rows.length || j < 0 || j >= stages.length) return;
  startEdit(stages[j], rows[i]);
}

function stageCounts(n) {
  const c = {checked: 0, total: 0, diff: 0, wait: 0, out: 0, sr: 0};
  for (const e of roster(dayOf(n))) {
    const st = status(n, e.car);
    if (st.out) c.out++;
    if (st.s === 'sr') c.sr++;
    if (st.s === 'out' || st.s === 'none') continue;
    if (st.s === 'wait') { c.wait++; continue; }
    c.total++;
    if (CHECKED.has(st.s)) c.checked++;
    if (st.s === 'diff' || st.s === 'changed' || st.s === 'mdiff') c.diff++;
  }
  return c;
}

function applyWhatsApp(text) {
  const n = S.ui.stage;
  if (n == null) return;
  const cars = new Set(roster(dayOf(n)).map(e => e.car));
  const log = [];
  for (const line of String(text).split(/\r?\n/)) {
    if (!line.trim()) continue;
    const parsed = parseFinish(line) || parseRetirement(line);
    if (!parsed || parsed.value == null) { log.push({cls: 'muted', text: `Okunamadı: “${line.trim().slice(0, 60)}”`}); continue; }
    const {car, value} = parsed;
    if (!cars.has(car)) { log.push({cls: 'bad', text: `#${car} bu günün listesinde yok – alınmadı`}); continue; }
    const key = `${n}:${car}`;
    const before = S.marks[key]?.wa;
    S.marks[key] = {...(S.marks[key] || {}), wa: value};
    delete S.marks[key].q;
    const st = status(n, car);
    const note = before != null && before !== value ? ` (önceki hakem bildirimi ${showValue(before)})` : '';
    if (st.s === 'ok') log.push({cls: 'good', text: `#${car} ${showValue(value)} ✓ TOSFED ile aynı${note}`});
    else if (st.s === 'diff') {
      const delta = typeof value === 'number' && st.t != null ? ` (fark ${((value - st.t) / 1000).toFixed(1)} sn)` : '';
      log.push({cls: 'bad', text: `#${car} hakem ${showValue(value)} ≠ TOSFED ${showValue(st.official)}${delta}${note}`});
    }
    else log.push({cls: 'info', text: `#${car} ${showValue(value)} kaydedildi – TOSFED kaydı bekleniyor${note}`});
  }
  save('marks', S.marks);
  S.log = log.concat(S.log).slice(0, 60);
  renderGrid(); renderPanel();
}

// ---------- arayüz ----------
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const $ = id => document.getElementById(id);
const stageLabel = s => `ÖE${s.n}`;

const CSS = `
:root{--bg:#f4f6f8;--panel:#fff;--ink:#14212b;--muted:#5d6f7c;--line:#dbe3e9;--head:#eaf0f4;--accent:#0f5b85;--accent-ink:#fff;
--ok:#dff4e7;--ok-ink:#0b6b3a;--bad:#ffe1e1;--bad-ink:#a3151d;--warn:#ffefd0;--warn-ink:#8a5300;--info:#e2efff;--info-ink:#1b4f91;--sel:#fff7c2;--out:#f0f2f4;--sr:#ece6ff;--sr-ink:#5a3aa8}
@media (prefers-color-scheme:dark){:root{--bg:#0f161c;--panel:#17212a;--ink:#e3ebf1;--muted:#93a6b4;--line:#2a3a46;--head:#1f2c36;--accent:#4aa8de;--accent-ink:#06131c;
--ok:#123a26;--ok-ink:#7fe0a8;--bad:#4a1a1e;--bad-ink:#ff9da2;--warn:#46340f;--warn-ink:#f5c56a;--info:#152f4d;--info-ink:#9cc8ff;--sel:#3d3712;--out:#1c252d;--sr:#2c2448;--sr-ink:#c9b8ff}}
*{box-sizing:border-box}html,body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.35 system-ui,-apple-system,"Segoe UI",sans-serif}
button,input,textarea,select{font:inherit;color:inherit}
.top{position:sticky;top:0;z-index:20;background:var(--panel);border-bottom:1px solid var(--line);padding:10px 16px;display:flex;flex-wrap:wrap;gap:10px 16px;align-items:center}
.brand{font-weight:700;font-size:16px}.brand small{display:block;font-weight:500;color:var(--muted);font-size:12px}
.days{display:flex;gap:4px}.days button,.tabs button{border:1px solid var(--line);background:var(--panel);border-radius:8px;padding:6px 12px;cursor:pointer}
.days button.on,.tabs button.on{background:var(--accent);color:var(--accent-ink);border-color:var(--accent)}
.btn{border:1px solid var(--line);background:var(--panel);border-radius:8px;padding:6px 12px;cursor:pointer}.btn.primary{background:var(--accent);border-color:var(--accent);color:var(--accent-ink);font-weight:600}
.btn:disabled{opacity:.5;cursor:default}.chk{display:flex;align-items:center;gap:6px;color:var(--muted)}
.find{width:110px;border:1px solid var(--line);border-radius:8px;padding:6px 8px;background:var(--panel)}
.status{font-size:12px;color:var(--muted);margin-left:auto;text-align:right}.status .err{color:var(--bad-ink)}
.layout{display:grid;grid-template-columns:minmax(0,1fr) 500px;gap:14px;padding:14px 16px}
@media (max-width:1250px){.layout{grid-template-columns:1fr}}
.layout.nopanel{grid-template-columns:1fr}.layout.nopanel .panel{display:none}
.scroll{transition:none}.panel-head{display:flex;justify-content:space-between;align-items:flex-start;gap:10px}.panel-close{border:1px solid var(--line);background:var(--panel);border-radius:8px;padding:4px 10px;cursor:pointer;color:var(--muted);white-space:nowrap}
.card{background:var(--panel);border:1px solid var(--line);border-radius:12px}
.scroll{overflow:auto;max-height:calc(100vh - 110px)}
table{border-collapse:separate;border-spacing:0;width:100%}
th,td{border-bottom:1px solid var(--line);padding:5px 7px;white-space:nowrap;vertical-align:middle}
thead th{position:sticky;top:0;background:var(--head);font-size:12px;color:var(--muted);text-align:left;z-index:2}
thead tr:nth-child(2) th{top:var(--h1,52px)}
.grid td.ord,.grid th.ord{position:sticky;left:0;width:44px;min-width:44px;max-width:44px;background:var(--panel);z-index:1;color:var(--muted);text-align:center}
.grid td.no,.grid th.no{position:sticky;left:44px;width:60px;min-width:60px;background:var(--panel);z-index:1;font-weight:700;font-size:16px;text-align:center;border-right:2px solid var(--line)}
.grid thead th.no,.grid thead th.ord{z-index:3;background:var(--head);font-size:12px}
.grid td.pi{min-width:170px}.pi b{display:block;font-weight:600}.pi span{font-size:12px;color:var(--muted)}
th.stg{cursor:pointer;border-left:2px solid var(--line);text-align:center;color:var(--ink)}th.stg small{display:block;font-weight:400;color:var(--muted)}
th.stg.sel{background:var(--sel)}th.stg .prog{font-weight:600;color:var(--ok-ink)}th.stg .prog.bad{color:var(--bad-ink)}
td.t{border-left:2px solid var(--line);text-align:right;font-variant-numeric:tabular-nums;cursor:pointer;min-width:96px;padding:7px 9px;line-height:1.35;font-size:15px;font-weight:600;vertical-align:top}
td.t .cum,td.t .alt,td.t .gap,td.num .gap{display:block;font-size:12.5px;font-weight:500;white-space:nowrap}td.t .cum{color:var(--muted)}td.t .gap,td.num .gap{color:var(--ink);opacity:.85}td.t .gap.faster,td.num .gap.faster{color:var(--ok-ink);opacity:1}
.grid tbody tr{height:68px}.grid tbody td{vertical-align:top;padding-top:8px}.grid td.k{vertical-align:middle}td.num{font-size:14px}
td.k{width:30px;text-align:center;font-weight:700;cursor:pointer;border-left:1px dashed var(--line)}
td.sel{box-shadow:inset 0 0 0 9999px color-mix(in srgb,var(--sel) 45%,transparent)}
.s-ok,.s-okm{background:var(--ok);color:var(--ok-ink)}.s-diff{background:var(--bad);color:var(--bad-ink)}
.s-changed{background:var(--warn);color:var(--warn-ink)}.s-mdiff{background:var(--bad);color:var(--bad-ink)}.man{color:var(--info-ink);font-style:italic}input.cell-in{width:78px;border:2px solid var(--accent);border-radius:5px;padding:2px 4px;text-align:right;background:var(--panel);font-variant-numeric:tabular-nums}input.cell-in.bad{border-color:var(--bad-ink)}.s-sr{background:var(--sr);color:var(--sr-ink)}td.k.s-sr{font-size:10px}.s-wait{background:var(--info);color:var(--info-ink)}
.s-out{background:var(--out);color:var(--muted);font-size:12px}td.t.s-ok,td.t.s-okm,td.t.s-todo{color:var(--ink)}td.t.is-out b{color:var(--bad-ink);letter-spacing:.5px}
td.num{text-align:right;font-variant-numeric:tabular-nums}td.num.part{color:var(--muted);font-style:italic}
input.pen{width:66px;border:1px solid var(--line);border-radius:6px;padding:3px 5px;text-align:right;background:var(--panel)}
input.pen.bad{border-color:var(--bad-ink)}
tr.hit td{animation:flash 1.6s}@keyframes flash{0%,60%{background:var(--sel)}}
tr.extra td.pi span::after{content:" · start listesinde yok";color:var(--warn-ink)}
.panel{padding:14px;display:flex;flex-direction:column;gap:12px;align-self:start;position:sticky;top:70px;max-height:calc(100vh - 84px);overflow:auto}
.panel h2{margin:0;font-size:18px}.panel .sub{color:var(--muted);font-size:13px}
.meter{height:8px;background:var(--line);border-radius:6px;overflow:hidden}.meter i{display:block;height:100%;background:var(--ok-ink)}
textarea{width:100%;min-height:76px;border:1px solid var(--line);border-radius:8px;padding:8px;background:var(--panel);resize:vertical}
.row{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.log{font-size:12px;max-height:140px;overflow:auto;border-top:1px solid var(--line);padding-top:6px}.log div{padding:2px 0}
.good{color:var(--ok-ink)}.bad{color:var(--bad-ink)}.info{color:var(--info-ink)}.muted{color:var(--muted)}
.tabs{display:flex;gap:4px}
#ptable{overflow-x:auto}.cls th,.cls td{font-size:12px;padding:4px 5px}.cls td.k{cursor:pointer}
.legend{display:flex;flex-wrap:wrap;gap:6px;font-size:11px}.legend span{padding:2px 6px;border-radius:5px}
.empty{padding:30px;text-align:center;color:var(--muted)}
.offline{background:var(--warn);color:var(--warn-ink);font-weight:700;border-radius:8px;padding:6px 10px;font-size:12px;letter-spacing:.5px}
.ver{font-size:11px;font-weight:600;color:var(--muted);border:1px solid var(--line);border-radius:6px;padding:1px 5px;vertical-align:middle}
.notice{margin:0 16px;padding:8px 12px;border-radius:8px;background:var(--warn);color:var(--warn-ink);font-size:13px}
`;

function shell() {
  document.open();
  document.write(`<!doctype html><html lang="tr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Derece Kontrol</title><style>${CSS}</style></head><body>
<header class="top">
  <div class="brand">⏱ Derece Kontrol <span class="ver" title="Sürüm">v${VERSION}</span><small id="rally">Yarış #${esc(RALLY)}</small></div>
  <div class="days" id="days"></div>
  ${OFFLINE ? '<span class="offline">ÇEVRİMDIŞI YEDEK</span>' : `<button class="btn primary" id="refresh">Yenile</button>
  <label class="chk"><input type="checkbox" id="auto"> Otomatik (${AUTO_SECONDS} sn)</label>`}
  <label class="chk"><input type="checkbox" id="only"> Yalnızca kontrol bekleyenler</label>
  <select class="find" id="lines" style="width:auto" title="Derecenin altındaki satırlar"><option value="both">Alt satır: fark + toplam</option><option value="gap">Alt satır: üstteki araca fark</option><option value="cum">Alt satır: toplam (Σ)</option><option value="none">Alt satır: yok</option></select>
  <input class="find" id="find" placeholder="Kapı no…" inputmode="numeric">
  <button class="btn" id="panelbtn" title="Sağ paneli aç / kapat (P tuşu)"></button>
  <button class="btn" id="csv">Excel/CSV</button>
  <button class="btn" id="backup" title="Site çökerse açabileceğin tek dosyalık kopya">Yedek indir</button>
  ${OFFLINE ? '' : '<button class="btn" id="restore" title="Çevrimdışı yedekte girdiklerini buraya aktar">Yedekten al</button><input type="file" id="restorefile" accept=".html,.htm,.json" hidden>'}
  <div class="status" id="status"></div>
</header>
<div id="notices"></div>
<main class="layout" id="layout">
  <section class="card scroll" id="gridwrap"><div id="grid" class="empty">Yükleniyor…</div></section>
  <aside class="card panel">
    <div class="panel-head"><div><h2 id="ptitle">Etap</h2><div class="sub" id="psub"></div></div><button class="panel-close" id="panelclose" title="Paneli gizle – dereceler tam ekran">Gizle »</button></div>
    <div class="meter"><i id="pmeter" style="width:0"></i></div>
    <div>
      <div class="sub" style="margin-bottom:4px">Hakem derecesi gir veya WhatsApp mesajlarını yapıştır: kapı no + derece (ör. <b>15 10:01.7</b>, <b>12 DNF</b>). Enter = ekle.</div>
      <textarea id="wa" placeholder="15, 10:01.7&#10;2 numara 5:46,5&#10;12 DNF"></textarea>
      <div class="row" style="margin-top:6px"><button class="btn primary" id="waadd">Karşılaştır</button><span class="sub" id="wahint"></span></div>
    </div>
    <div class="log" id="log"></div>
    <div class="tabs" id="tabs"><button data-tab="stage">Etap klasmanı</button><button data-tab="overall">Genel klasman</button></div>
    <div id="ptable"></div>
    <div class="legend">
      <span class="s-okm">✓ kontrol edildi</span><span class="s-diff">✗ hakemle farklı</span>
      <span class="s-changed">! sonradan değişti</span><span class="s-wait">… TOSFED bekleniyor</span><span class="s-sr">SR süper ralli (otomatik)</span><span class="man">✎ elle girildi</span><span class="s-mdiff">≠ elle ≠ TOSFED</span><span class="s-out">DNF/DNS (önceki etaptan)</span>
    </div>
    <div class="sub"><b>K</b> sütununa tıklamak “q” işaretini koyar / kaldırır. <b>Derece</b> hücresine tıklayıp elle derece veya DNF yazabilirsin (Enter = alttaki araç, Tab = sonraki etap, Esc = vazgeç). İşaretler ve elle girilenler bu tarayıcıda saklanır.
      <button class="btn" id="reset" style="margin-top:6px">Bu yarışın işaretlerini sil</button></div>
  </aside>
</main></body></html>`);
  document.close();

  if (!OFFLINE) {
    $('refresh').onclick = () => refresh(true);
    $('auto').checked = S.ui.auto;
    $('auto').onchange = e => { S.ui.auto = e.target.checked; saveUi(); };
    $('restore').onclick = () => $('restorefile').click();
    $('restorefile').onchange = e => { const file = e.target.files[0]; e.target.value = ''; if (file) restoreBackup(file); };
  }
  $('backup').onclick = downloadBackup;
  $('only').checked = S.ui.only;
  $('panelbtn').onclick = togglePanel;
  $('panelclose').onclick = togglePanel;
  document.addEventListener('keydown', e => {
    if ((e.key === 'p' || e.key === 'P') && !e.metaKey && !e.ctrlKey && !e.altKey && !e.target.closest('input, textarea, select')) togglePanel();
  });
  applyPanel();
  $('only').onchange = e => { S.ui.only = e.target.checked; saveUi(); renderGrid(); };
  $('lines').value = S.ui.lines;
  $('lines').onchange = e => { S.ui.lines = e.target.value; saveUi(); renderGrid(); };
  $('find').onkeydown = e => { if (e.key === 'Enter') findCar(e.target.value); };
  $('csv').onclick = exportCsv;
  $('waadd').onclick = () => { applyWhatsApp($('wa').value); $('wa').value = ''; $('wa').focus(); };
  $('wa').onkeydown = e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); $('waadd').click(); } };
  $('tabs').onclick = e => { const t = e.target.dataset.tab; if (t) { S.ui.tab = t; saveUi(); renderPanel(); } };
  $('reset').onclick = () => {
    if (!confirm('Bu yarış için tüm kontrol işaretleri, hakem dereceleri ve cezalar silinsin mi? (Elle girdiğin dereceler silinmez.)')) return;
    S.marks = {}; S.pen = {}; S.log = []; save('marks', S.marks); save('pen', S.pen); renderAll();
  };
  $('grid').addEventListener('click', e => {
    const head = e.target.closest('th[data-stage]');
    if (head) { S.ui.stage = +head.dataset.stage; saveUi(); renderGrid(); renderPanel(); return; }
    const cell = e.target.closest('td.k[data-k]');
    if (cell) { const [n, car] = cell.dataset.k.split(':').map(Number); toggle(n, car); }
  });
  // Derece hücresi mousedown ile açılır: önceki hücre kaydedilip tablo yenilense de tıklama kaybolmaz.
  $('grid').addEventListener('mousedown', e => {
    if (e.button !== 0 || e.target.closest('input')) return;
    const edit = e.target.closest('td[data-e]');
    if (!edit) return;
    e.preventDefault();
    const [n, car] = edit.dataset.e.split(':').map(Number);
    startEdit(n, car);
  });
  $('grid').addEventListener('change', e => {
    if (!e.target.classList.contains('pen')) return;
    const value = parsePenalty(e.target.value);
    const key = `${S.ui.day}:${e.target.dataset.car}`;
    if (Number.isNaN(value)) { e.target.classList.add('bad'); return; }
    if (value) S.pen[key] = value; else delete S.pen[key];
    save('pen', S.pen); renderGrid(); renderPanel();
  });
  $('ptable').addEventListener('click', e => {
    const cell = e.target.closest('td[data-k]');
    if (cell) { const [n, car] = cell.dataset.k.split(':').map(Number); toggle(n, car); }
  });
}
const saveUi = () => save('ui', {day: S.ui.day, stage: S.ui.stage, tab: S.ui.tab, only: S.ui.only, auto: S.ui.auto, lines: S.ui.lines, panel: S.ui.panel});

function renderAll() { renderTop(); renderStatus(); renderGrid(); renderPanel(); }
// Sağ panel gizlenince tablo tüm genişliği kullanır; tercih hatırlanır.
function applyPanel() {
  $('layout').classList.toggle('nopanel', !S.ui.panel);
  $('panelbtn').textContent = S.ui.panel ? 'Paneli gizle »' : '« Paneli göster';
  $('panelbtn').classList.toggle('primary', !S.ui.panel);
}
function togglePanel() { S.ui.panel = !S.ui.panel; saveUi(); applyPanel(); }

function renderTop() {
  $('rally').textContent = S.meta?.name || `Yarış #${RALLY}`;
  document.title = `Derece Kontrol · ${S.meta?.name || RALLY}`;
  const days = S.meta?.days || [];
  $('days').innerHTML = days.map(d => `<button data-day="${d.d}" class="${d.d === S.ui.day ? 'on' : ''}">${d.d}. Gün</button>`).join('');
  $('days').onclick = e => {
    const d = +e.target.dataset.day;
    if (!d) return;
    S.ui.day = d; S.ui.stage = defaultStage(d); saveUi(); renderAll();
  };
}

function renderStatus() {
  const at = S.at ? new Date(S.at).toLocaleString('tr-TR', {day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit'}) : '—';
  const sinceBackup = S.backupAt ? Math.round((Date.now() - new Date(S.backupAt)) / 60000) : null;
  const userData = Object.keys(S.manual).length + Object.keys(S.marks).length + Object.keys(S.pen).length > 0;
  const backupOld = userData && (sinceBackup == null || sinceBackup >= BACKUP_WARN_MIN);
  const backupText = sinceBackup == null ? 'Yedek alınmadı' : `Son yedek ${sinceBackup < 1 ? 'az önce' : sinceBackup + ' dk önce'}`;
  $('status').innerHTML = (OFFLINE ? `TOSFED verisi: ${esc(at)}` : S.busy ? 'TOSFED okunuyor…' : `Son güncelleme ${esc(at)}`) +
    `<div class="${backupOld ? 'err' : ''}">${backupText}</div>` +
    (S.errors.length ? `<div class="err">${S.errors.map(esc).join('<br>')}</div>` : '');
  if (!OFFLINE) $('refresh').disabled = S.busy;
  $('backup').classList.toggle('primary', backupOld);
  const notices = [];
  if (!STORAGE_OK) notices.push('Bu tarayıcı burada kayıt tutamıyor: girdiklerin sayfa kapanınca kaybolur. Kapatmadan önce “Yedek indir”e bas.');
  if (OFFLINE) notices.push(`Çevrimdışı yedek (${new Date(SNAP.savedAt).toLocaleString('tr-TR')}). TOSFED’e bağlanmaz; girdiklerin bu bilgisayarda bu dosyaya özel saklanır. Site geri gelince burada “Yedek indir”e bas, sonra TOSFED’de aracı açıp “Yedekten al” ile o dosyayı seç.`);
  if (S.meta && !S.start[S.ui.day]?.length) notices.push(`${S.ui.day}. gün start listesi henüz yayımlanmamış; önceki günün listesi ve sonuçlarda görünen araçlar kullanılıyor.`);
  $('notices').innerHTML = notices.map(n => `<p class="notice">${esc(n)}</p>`).join('');
}

function totals(d, car) {
  let sum = 0, complete = true, any = false;
  for (const s of dayStages(d)) {
    if (!stageHasData(s.n)) continue;
    const t = timeOf(s.n, car);
    if (t == null) { complete = false; continue; }
    sum += t; any = true;
  }
  const pen = S.pen[`${d}:${car}`] || 0;
  return {sum: any ? sum : null, pen, total: any ? sum + pen : null, complete};
}

function renderGrid() {
  const wrap = $('gridwrap');
  // Otomatik yenileme, yazılmakta olan hücreyi silmesin.
  if (editing) return;
  if (!S.meta) { $('grid').className = 'empty'; $('grid').textContent = S.busy ? 'TOSFED okunuyor…' : 'Veri yok. Yenile’ye basın.'; return; }
  const scroll = [wrap.scrollTop, wrap.scrollLeft];
  const active = document.activeElement && document.activeElement.classList.contains('pen') ? document.activeElement.dataset.car : null;
  const d = S.ui.day;
  const stages = dayStages(d);
  const list = roster(d);
  // Gün sırası yalnızca o günün tüm başlamış etaplarında derecesi olanlar arasında.
  const dayTotals = list.map(e => ({car: e.car, ...totals(d, e.car)}))
    .map(x => ({car: x.car, ms: x.complete ? x.total : null}));
  const ranks = positions(dayTotals);
  const dayDiffs = prevDiffs(dayTotals);
  // Filtre açık olsa da fark, tam listedeki bir üst araca göre hesaplanır.
  const stageDiffs = new Map(stages.map(s => [s.n, prevDiffs(list.map(e => ({car: e.car, ms: timeOf(s.n, e.car)})))]));

  let html = '<table class="grid"><thead><tr><th class="ord" rowspan="2">Sıra</th><th class="no" rowspan="2">Kapı No</th><th rowspan="2">Pilot / Co-Pilot</th><th rowspan="2">Sınıf</th>';
  for (const s of stages) {
    const c = stageCounts(s.n);
    const prog = c.total ? `<small class="prog ${c.diff ? 'bad' : ''}">✓ ${c.checked}/${c.total}${c.diff ? ` · ✗ ${c.diff}` : ''}${c.wait ? ` · … ${c.wait}` : ''}${c.out ? ` · yarış dışı ${c.out}` : ''}${c.sr ? ` · SR ${c.sr}` : ''}</small>` : '<small>derece yok</small>';
    html += `<th colspan="2" class="stg ${s.n === S.ui.stage ? 'sel' : ''}" data-stage="${s.n}" title="Etabı seç">${stageLabel(s)}<small>${esc(s.name)}${s.km ? ` · ${s.km} km` : ''}</small>${prog}</th>`;
  }
  html += '<th rowspan="2">ÖE Toplam</th><th rowspan="2">Ceza</th><th rowspan="2">Gün Toplam</th><th rowspan="2">Sıra</th></tr><tr>';
  for (const s of stages) html += `<th class="${s.n === S.ui.stage ? 'sel' : ''}" style="text-align:right">Derece</th><th>K</th>`;
  html += '</tr></thead><tbody>';
  let shown = 0;
  for (const e of list) {
    const states = stages.map(s => status(s.n, e.car));
    if (S.ui.only && !states.some(st => ['todo', 'diff', 'changed', 'wait', 'mdiff'].includes(st.s))) continue;
    shown++;
    html += `<tr data-car="${e.car}" class="${e.extra ? 'extra' : ''}"><td class="ord">${e.order || ''}</td><td class="no">${e.car}</td>
      <td class="pi"><b>${esc(e.pilot)}</b><span>${esc(e.copilot)}</span></td><td>${esc(e.cls)}</td>`;
    let cum = 0, cumOk = true;
    stages.forEach((s, i) => {
      const st = states[i];
      if (st.t != null && cumOk) cum += st.t; else if (stageHasData(s.n)) cumOk = false;
      const sel = s.n === S.ui.stage ? ' sel' : '';
      const key = `${s.n}:${e.car}`;
      let main = '';
      if (st.t != null) main = fmt(st.t) + (st.restart ? ' <small title="Restart">R</small>' : '');
      else if (st.out) main = `<b>${esc(st.out.type)}</b>`;
      if (st.fromManual) main = `<span class="man" title="Elle girildi – TOSFED’de yok">✎ ${main}</span>`;
      else if (st.man != null && st.s !== 'mdiff') main = `<span title="Elle girdiğin derece TOSFED ile aynı">${main}</span><small class="man"> ✎</small>`;
      // Uyarı satırı (varsa) + sıra/öndekine fark + kümülatif toplam; hiçbiri diğerini gizlemez.
      let alt = '';
      if (st.s === 'mdiff') alt += `<span class="alt">elle ${esc(showValue(st.man))}</span>`;
      else if (st.s === 'diff' || st.s === 'wait') alt += `<span class="alt">hakem ${esc(showValue(st.wa))}</span>`;
      else if (st.s === 'changed') alt += `<span class="alt">kontrolde ${esc(showValue(st.q))}</span>`;
      else if (st.out && st.out.reason && !st.carry) alt += `<span class="cum">${esc(st.out.reason)}</span>`;
      else if (st.sr) alt += `<span class="alt">${esc(st.listed.type)} → süper ralli</span>`;
      const diff = stageDiffs.get(s.n).get(e.car);
      if (st.t != null && diff != null && ['both', 'gap'].includes(S.ui.lines)) alt += `<span class="gap ${diff < 0 ? 'faster' : ''}" title="Üstteki araca göre fark">${diffText(diff)}</span>`;
      if (st.t != null && ['both', 'cum'].includes(S.ui.lines) && i > 0 && cumOk) alt += `<span class="cum" title="${i + 1} etap toplamı">Σ ${fmt(cum)}</span>`;
      const tip = esc([LABEL[st.s], st.out && st.out.reason, st.sr && `${st.listed.type}: ${st.listed.reason}`].filter(Boolean).join(' · '));
      const click = (st.official != null || st.s === 'wait') && !['sr', 'mdiff'].includes(st.s) ? ` data-k="${key}"` : '';
      const outClass = st.out ? ' is-out' : '';
      html += `<td class="t s-${st.s}${outClass}${sel}" data-e="${key}" title="${tip} · Derece girmek için tıkla">${main}${alt}</td><td class="k s-${st.s}${sel}"${click} title="${tip}">${SYMBOL[st.s]}</td>`;
    });
    const tot = totals(d, e.car);
    const penText = tot.pen ? fmt(tot.pen) : '';
    html += `<td class="num ${tot.complete ? '' : 'part'}">${fmt(tot.sum)}</td>
      <td><input class="pen" data-car="${e.car}" value="${esc(penText)}" placeholder="0" title="Saniye veya dk:sn (ör. 10 veya 1:00)"></td>
      <td class="num ${tot.complete ? '' : 'part'}"><b>${fmt(tot.total)}</b>${['both', 'gap'].includes(S.ui.lines) && dayDiffs.has(e.car) ? `<span class="gap ${dayDiffs.get(e.car) < 0 ? 'faster' : ''}">${diffText(dayDiffs.get(e.car))}</span>` : ''}</td><td class="num">${ranks.get(e.car) || ''}</td></tr>`;
  }
  if (!shown) html += `<tr><td colspan="${8 + stages.length * 2}" class="empty">${S.ui.only ? 'Kontrol bekleyen derece yok. 🎉' : 'Start listesi henüz yok.'}</td></tr>`;
  html += '</tbody></table>';
  $('grid').className = '';
  $('grid').innerHTML = html;
  const firstRow = $('grid').querySelector('thead tr');
  if (firstRow) $('grid').style.setProperty('--h1', firstRow.getBoundingClientRect().height + 'px');
  wrap.scrollTop = scroll[0]; wrap.scrollLeft = scroll[1];
  if (active) { const input = $('grid').querySelector(`input.pen[data-car="${active}"]`); if (input) input.focus(); }
}

function renderPanel() {
  const n = S.ui.stage;
  const stage = S.meta?.stages.find(s => s.n === n);
  [...$('tabs').children].forEach(b => b.classList.toggle('on', b.dataset.tab === S.ui.tab));
  $('log').innerHTML = S.log.map(l => `<div class="${l.cls}">${esc(l.text)}</div>`).join('');
  if (!stage) { $('ptitle').textContent = 'Etap seçin'; $('psub').textContent = ''; $('ptable').innerHTML = ''; return; }
  const c = stageCounts(n);
  $('ptitle').textContent = `${stageLabel(stage)} ${stage.name || ''}`;
  $('psub').textContent = `${stage.km ? stage.km + ' km · ' : ''}${dayOf(n)}. gün · ✓ ${c.checked}/${c.total} kontrol edildi` +
    (c.diff ? ` · ✗ ${c.diff} fark` : '') + (c.wait ? ` · … ${c.wait} TOSFED bekliyor` : '') + (c.out ? ` · ${c.out} yarış dışı` : '') + (c.sr ? ` · ${c.sr} süper ralli` : '');
  $('pmeter').style.width = c.total ? `${Math.round(c.checked / c.total * 100)}%` : '0';
  $('wahint').textContent = `→ ${stageLabel(stage)} için`;
  $('ptable').innerHTML = S.ui.tab === 'overall' ? overallTable(n) : stageTable(n, stage);
}

function stageTable(n, stage) {
  const r = S.res[n] || {rows: {}, out: {}, overall: {}};
  if (!stageHasData(n)) return '<p class="empty">Bu etapta henüz derece yok.</p>';
  const cars = new Set([...roster(dayOf(n)).map(e => e.car), ...Object.keys(r.rows).map(Number)]);
  const rows = [...cars].map(car => ({...(r.rows[car] || {}), car, ms: timeOf(n, car), manual: !(r.rows[car] && r.rows[car].ms != null)}))
    .filter(x => x.ms != null).sort((a, b) => a.ms - b.ms);
  const best = rows[0]?.ms;
  const classPos = {};
  const counter = {};
  for (const x of rows) { const info = carInfo(x.car); const k = info.cls || x.cls; counter[k] = (counter[k] || 0) + 1; classPos[x.car] = counter[k]; }
  let html = '<table class="cls"><thead><tr><th>Sıra</th><th>Kapı No</th><th>Pilot</th><th>Sınıf</th><th style="text-align:right">Derece</th><th style="text-align:right">1.’ye</th><th style="text-align:right">Öndekine</th><th style="text-align:right">km/s</th><th>K</th></tr></thead><tbody>';
  rows.forEach((x, i) => {
    const st = status(n, x.car);
    const info = carInfo(x.car);
    const speed = stage.km ? (stage.km / (x.ms / 3600000)).toFixed(1) : '';
    html += `<tr><td>${i + 1}</td><td><b>#${x.car}</b></td><td>${esc(info.pilot || x.pilot)}</td><td>${esc(info.cls || x.cls)} <small class="muted">(${classPos[x.car]})</small></td>
      <td class="num">${x.manual ? '<span class="man">✎</span> ' : ''}${fmt(x.ms)}</td><td class="num">${gap(x.ms - best)}</td><td class="num">${i ? gap(x.ms - rows[i - 1].ms) : ''}</td><td class="num">${speed}</td>
      <td class="k s-${st.s}" data-k="${n}:${x.car}" title="${esc(LABEL[st.s])}">${SYMBOL[st.s]}</td></tr>`;
  });
  const outs = Object.entries(r.out);
  for (const car of cars) {
    const m = manualOf(n, car);
    if (typeof m === 'string' && !r.rows[car] && !r.out[car]) outs.push([String(car), {type: m, reason: 'elle girildi'}]);
  }
  if (outs.length) {
    html += `<tr><th colspan="9">DNS / DNF / DSQ</th></tr>` + outs.map(([car, o]) =>
      { const st = status(n, +car); return `<tr class="${st.carry ? 's-out' : ''}"><td>${esc(o.type)}</td><td><b>#${car}</b></td><td colspan="6">${esc(carInfo(+car).pilot || o.crew)} · ${esc(o.reason)}${st.carry ? ' <small class="muted">(önceki etaptan)</small>' : ''}</td>` +
        `<td class="k s-${st.s}" data-k="${n}:${car}" title="${esc(LABEL[st.s])}">${SYMBOL[st.s]}</td></tr>`; }).join('');
  }
  return html + '</tbody></table>';
}

function overallTable(n) {
  const upto = S.meta.stages.filter(s => s.n <= n && stageHasData(s.n));
  const r = S.res[n] || {rows: {}, out: {}, overall: {}};
  if (!stageHasData(n)) return '<p class="empty">Bu etapta henüz derece yok.</p>';
  const lastDay = dayOf(n);
  const rows = [];
  const cars = new Set([...roster(lastDay).map(e => e.car), ...Object.keys(r.rows).map(Number)]);
  for (const car of [...cars].filter(c => timeOf(n, c) != null)) {
    let sum = 0, missing = [];
    for (const s of upto) {
      const t = timeOf(s.n, car);
      if (t == null) missing.push(s.n); else sum += t;
    }
    let pen = 0;
    for (const day of S.meta.days) if (day.d <= lastDay) pen += S.pen[`${day.d}:${car}`] || 0;
    rows.push({car, total: sum + pen, missing, tosfed: (r.overall || {})[car] ?? null});
  }
  rows.sort((a, b) => (a.missing.length - b.missing.length) || (a.total - b.total));
  const best = rows[0]?.total;
  let html = `<div class="sub" style="margin-bottom:6px">ÖE1–ÖE${n} toplamı + girilen cezalar. TOSFED sütunu sitenin genel klasmanıdır; farklıysa kırmızı.</div>
    <table class="cls"><thead><tr><th>Sıra</th><th>Kapı No</th><th>Pilot</th><th style="text-align:right">Toplam</th><th style="text-align:right">1.’ye</th><th style="text-align:right">Öndekine</th><th style="text-align:right">TOSFED</th></tr></thead><tbody>`;
  rows.forEach((x, i) => {
    const same = x.tosfed == null || x.tosfed === x.total;
    html += `<tr><td>${x.missing.length ? '' : i + 1}</td><td><b>#${x.car}</b></td><td>${esc(carInfo(x.car).pilot)}</td>
      <td class="num">${fmt(x.total)}${x.missing.length ? ` <small class="muted">(ÖE${x.missing.join(',')} yok)</small>` : ''}</td>
      <td class="num">${x.missing.length ? '' : gap(x.total - best)}</td><td class="num">${i && !x.missing.length ? gap(x.total - rows[i - 1].total) : ''}</td>
      <td class="num ${same ? '' : 's-diff'}" title="${same ? '' : 'Hesaplanan toplamdan farklı (ceza veya düzeltme olabilir)'}">${fmt(x.tosfed)}</td></tr>`;
  });
  return html + '</tbody></table>';
}

function findCar(value) {
  const car = carNo(value);
  if (car == null) return;
  const row = $('grid').querySelector(`tr[data-car="${car}"]`);
  if (!row) { alert(`#${car} bu günün listesinde yok.`); return; }
  row.scrollIntoView({block: 'center'});
  row.classList.remove('hit'); void row.offsetWidth; row.classList.add('hit');
}

function exportCsv() {
  if (!S.meta) return;
  const d = S.ui.day;
  const stages = dayStages(d);
  const head = ['Sıra', 'Kapı No', 'Pilot', 'Co-Pilot', 'Sınıf'];
  for (const s of stages) head.push(`${stageLabel(s)} ${s.name}`, 'K', `Toplam ${s.n} sonu`);
  head.push('ÖE Toplam', 'Ceza', `${d}. Gün Toplam`);
  const lines = [head];
  for (const e of roster(d)) {
    const line = [e.order, e.car, e.pilot, e.copilot, e.cls];
    let cum = 0;
    for (const s of stages) {
      const st = status(s.n, e.car);
      if (st.t != null) cum += st.t;
      line.push(showValue(st.official), st.s === 'sr' ? 'SR' : CHECKED.has(st.s) ? 'q' : st.s === 'diff' ? 'FARK' : st.s === 'changed' ? 'DEĞİŞTİ' : '', st.t != null ? fmt(cum) : '');
    }
    const tot = totals(d, e.car);
    line.push(fmt(tot.sum), tot.pen ? fmt(tot.pen) : '', fmt(tot.total));
    lines.push(line);
  }
  const csv = '﻿' + lines.map(l => l.map(v => `"${String(v ?? '').replace(/"/g, '""')}"`).join(';')).join('\r\n');
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([csv], {type: 'text/csv;charset=utf-8'}));
  a.download = `derece-kontrol-${RALLY}-gun${d}.csv`;
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 5000);
}

// ---------- çevrimdışı yedek ----------
function buildBackup() {
  const snapshot = {
    format: 1, rally: RALLY, id: Date.now(), savedAt: new Date().toISOString(), at: S.at,
    meta: S.meta, start: S.start, res: S.res, marks: S.marks, pen: S.pen, manual: S.manual,
    ui: {day: S.ui.day, stage: S.ui.stage, tab: S.ui.tab, only: S.ui.only, lines: S.ui.lines},
  };
  // JSON içindeki bir "</script" yedek dosyasındaki betiği erken kapatmasın.
  const data = JSON.stringify(snapshot).replace(/</g, '\\u003c');
  const code = `(${app.toString()})();`.replace(/<\/script/gi, '<\\/script');
  const title = `Derece Kontrol Yedek · ${S.meta?.name || 'Yarış ' + RALLY}`;
  return `<!doctype html><html lang="tr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>${esc(title)}</title></head><body>` +
    `<p id="dk-loading" style="font:16px system-ui;padding:20px">Yedek açılıyor…</p>` +
    `<script>window.__DK_SNAPSHOT__ = ${data};<\/script>\n<script>${code}<\/script></body></html>`;
}
function downloadBackup() {
  closeEdit();
  const now = new Date();
  const stamp = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}_${String(now.getHours()).padStart(2, '0')}${String(now.getMinutes()).padStart(2, '0')}`;
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([buildBackup()], {type: 'text/html;charset=utf-8'}));
  a.download = `Derece-Kontrol-Yedek-${RALLY}-${stamp}.html`;
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 5000);
  S.backupAt = now.toISOString(); save('backupAt', S.backupAt);
  renderStatus();
}
function readSnapshot(text) {
  text = String(text).trim();
  if (text.startsWith('{')) return JSON.parse(text);
  const m = text.match(/window\.__DK_SNAPSHOT__\s*=\s*(\{[\s\S]*?\});<\/script>/);
  return m ? JSON.parse(m[1]) : null;
}
async function restoreBackup(file) {
  let snap = null;
  try { snap = readSnapshot(await file.text()); } catch (e) { snap = null; }
  if (!snap || !snap.rally) { alert('Bu dosya Derece Kontrol yedeği değil.'); return; }
  if (String(snap.rally) !== RALLY) { alert(`Bu yedek başka bir yarışa ait (#${snap.rally}). Şu an açık yarış #${RALLY}.`); return; }
  // Yalnızca kullanıcının girdikleri aktarılır; dereceler yine TOSFED'den gelir.
  const parts = [['manual', 'elle derece'], ['marks', 'kontrol işareti / hakem bildirimi'], ['pen', 'ceza']];
  const changes = parts.map(([key, label]) => {
    const incoming = snap[key] || {};
    const n = Object.keys(incoming).filter(k => JSON.stringify(incoming[k]) !== JSON.stringify(S[key][k])).length;
    return {key, label, n};
  });
  const total = changes.reduce((sum, c) => sum + c.n, 0);
  if (!total) { alert('Yedekte buradakinden farklı bir kayıt yok.'); return; }
  const when = snap.savedAt ? new Date(snap.savedAt).toLocaleString('tr-TR') : '';
  if (!confirm(`${when} tarihli yedekten aktarılacak:\n` + changes.filter(c => c.n).map(c => `• ${c.n} ${c.label}`).join('\n') +
      '\n\nAynı hücrelerde buradaki değerin üzerine yazılır. Devam edilsin mi?')) return;
  for (const {key} of changes) {
    Object.assign(S[key], snap[key] || {});
    save(key, S[key]);
  }
  S.log.unshift({cls: 'info', text: `Yedekten ${total} kayıt aktarıldı (${when}).`});
  renderAll();
}

function startApp() {
  shell();
  // document.open() pencere dinleyicilerini sildiği için shell()'den sonra eklenir.
  // Kayıt tutulamıyorsa yedeklenmemiş değişiklikle sayfa kapatılırken uyar.
  window.addEventListener('beforeunload', e => {
    if (!STORAGE_OK && S.changedAt && (!S.backupAt || S.changedAt > S.backupAt)) { e.preventDefault(); e.returnValue = ''; }
  });
  renderAll();
  refresh(true);
  if (!OFFLINE) {
    setInterval(() => {
      if (!S.ui.auto || S.busy || document.hidden) return;
      S.cycle++;
      refresh(S.cycle % FULL_EVERY === 0);
    }, AUTO_SECONDS * 1000);
  }
  setInterval(renderStatus, 60000);
}
// Yedek dosyası açılırken sayfa daha yükleniyor olabilir; yükleme bitince arayüzü kur.
if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', startApp);
else startApp();
})();
