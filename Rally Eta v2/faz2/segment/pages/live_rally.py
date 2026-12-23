"""Live race dashboard: one URL, every stage and every entrant."""

from datetime import datetime
import hashlib
import json
import time

import pandas as pd
import streamlit as st

from shared.config import get_db_path, get_model_path
from shared.services import get_prediction_service
from shared.ui_components import format_surface_label, render_method_explanations, render_page_header
from shared.race_selection import race_picker, retain_widgets
from src.prediction.live_rally import calculate_rally_tables, sort_stage_rows
from src.prediction.method_explanation import explain_methods
from src.scraper.tosfed_sonuc_scraper import TOSFEDSonucScraper


REFRESH_SECONDS = 60


def render():
    render_page_header(
        'Canlı Yarış',
        'Yarışı seçin, tüm pilotların derecelerini ve hesaplarını etap bazında görün.',
        badge='Yarış Takibi', eyebrow='Operasyon Modu',
    )
    url = race_picker('race_picker', 'race_watch_input',
                      st.session_state.get('race_watch_url') or st.session_state.get('selected_race_url', ''))
    start = st.button('Yarışı aç / verileri getir', type='primary', key='race_watch_start')
    if start:
        if not url.strip():
            st.error('Yarış sonuç URL’sini girin.')
        else:
            _refresh_race(force=True, source_url=url.strip())
    if not st.session_state.get('race_watch_url'):
        if st.session_state.get('race_watch_error'):
            st.warning(st.session_state['race_watch_error'])
        st.info('TOSFED listesinden yarışı seçip verileri getirin. Pilotları tek tek seçmeniz gerekmez.')
        return
    if url.strip() != st.session_state['race_watch_url']:
        st.warning('Aşağıda önceki yarışın verileri korunuyor. Yeni seçim için Yarışı aç / verileri getir’e basın.')
    st.toggle('Biten tüm etapları kullan (hedef etap hariç)', value=True, key='race_watch_all_stages')
    _render_live_content()


def _refresh_race(force=False, source_url=None):
    now = time.monotonic()
    if not force and now - st.session_state.get('race_watch_attempt', 0) < REFRESH_SECONDS:
        return
    st.session_state['race_watch_attempt'] = now
    try:
        with st.spinner('Etap sonuçları kontrol ediliyor; tüm pilotların hesapları güncelleniyor...'):
            scraper = TOSFEDSonucScraper()
            try:
                target_url = source_url or st.session_state['race_watch_url']
                snapshot = scraper.fetch_live_snapshot(target_url)
            finally:
                scraper.session.close()
            model = get_model_path()
            fingerprint = hashlib.sha256(json.dumps(
                ['baseline-v6', snapshot, get_db_path(), model.stat().st_mtime_ns if model.exists() else 0],
                sort_keys=True, ensure_ascii=False,
            ).encode()).hexdigest()
            changed_race = st.session_state.get('race_watch_url') != target_url
            if fingerprint != st.session_state.get('race_watch_fingerprint'):
                service = get_prediction_service() if snapshot.get('stages') else None
                details = {}
                tables = calculate_rally_tables(snapshot, service, all_completed_stages=True, details=details)
                st.session_state['race_watch_tables'] = tables
                st.session_state['race_watch_details'] = details
                st.session_state['race_watch_snapshot'] = snapshot
                st.session_state['race_watch_service'] = service
                st.session_state['race_watch_fingerprint'] = fingerprint
            st.session_state['race_watch_url'] = target_url
            if changed_race:
                st.session_state['race_watch_enabled'] = False
                st.session_state.pop('race_watch_stage', None)
                saved = st.session_state.setdefault('race_ui_values', {})
                saved['race_watch_enabled'] = False
                saved.pop('race_watch_stage', None)
                st.session_state['race_watch_retro_ss1'] = False
                st.session_state['race_watch_retro_pref'] = False
                saved['race_watch_retro_ss1'] = False
                st.session_state.pop('race_watch_retro_cache', None)
                st.session_state['race_watch_notional'] = {}
            st.session_state['race_watch_updated'] = datetime.now().strftime('%H:%M:%S')
            st.session_state.pop('race_watch_error', None)
    except Exception as exc:
        st.session_state['race_watch_error'] = f'Güncelleme alınamadı: {exc}'


@st.fragment(run_every='30s')
@retain_widgets('race_watch_enabled', 'race_watch_stage', 'race_watch_retro_ss1', 'race_watch_sort')
def _render_live_content():
    controls = st.columns([2, 1])
    enabled = controls[0].toggle('Otomatik güncelle (isteğe bağlı, 60 saniye)', value=False, key='race_watch_enabled')
    refresh = controls[1].button('Şimdi Yenile', key='race_watch_refresh', use_container_width=True)
    if refresh or enabled:
        _refresh_race(force=refresh)
    if st.session_state.get('race_watch_error'):
        st.warning(st.session_state['race_watch_error'])
        if st.session_state.get('race_watch_snapshot'):
            st.warning('Aşağıdaki tablo son başarılı güncellemedendir; yeni sonuçları içermeyebilir.')
    updated = st.session_state.get('race_watch_updated')
    if updated:
        st.caption(f'Son başarılı kontrol: {updated} · Takip {"açık" if enabled else "duraklatıldı"}.')
    st.caption('Otomatik güncelleme kapalıyken veriler sabit kalır. Şimdi Yenile’ye basarsanız güncellenir. '
               'Otomatik takibi kendiniz açarsanız bu sayfa açıkken çalışır.')
    snapshot = st.session_state.get('race_watch_snapshot')
    if not snapshot:
        return
    st.subheader(snapshot['rally_name'])
    st.caption(f"Zemin: {format_surface_label(snapshot.get('surface') or 'gravel')} "
               '(yarış adından belirlenir; yalnızca Baz Tahmin’i etkiler).')
    if snapshot.get('roster_warning'):
        st.info(snapshot['roster_warning'])
    stages = snapshot.get('stages', [])
    if not stages:
        st.info('Etap bilgileri henüz yayımlanmamış. Otomatik takip açıkken yeniden kontrol edilecek.')
        return
    stage_map = {int(stage['stage_number']): stage for stage in stages}
    options = sorted(stage_map)
    if st.session_state.get('race_watch_stage') not in options:
        st.session_state['race_watch_stage'] = options[0]
    all_stages = st.session_state.get('race_watch_all_stages', True)
    selected = st.selectbox(
        'Etap', options, key='race_watch_stage',
        format_func=lambda number: f"SS{number} · {stage_map[number]['stage_name']}",
    )
    notional = st.session_state.setdefault('race_watch_notional', {})
    cars = {str(r.get('car_number', '')).lstrip('#'): r.get('driver_name', '')
            for r in stage_map[selected].get('results', []) if r.get('car_number')}
    picked = st.multiselect(
        'Bu etapta notional (elle hesaplanıp girilmiş) dereceler — referans dışı tutulur',
        list(cars), default=[car for car in notional.get(selected, []) if car in cars],
        format_func=lambda car: f'#{car} {cars[car]}', key=f'race_watch_notional_{selected}',
    )
    if picked:
        notional[selected] = picked
    else:
        notional.pop(selected, None)
    rows = st.session_state.get('race_watch_tables', {}).get(selected, [])
    details = st.session_state.get('race_watch_details', {})
    if not all_stages or notional:
        fingerprint = ('tables-v1', st.session_state.get('race_watch_fingerprint'), all_stages,
                       tuple(sorted((number, tuple(sorted(cars))) for number, cars in notional.items())))
        cached = st.session_state.get('race_watch_variant_cache')
        if not cached or cached['fingerprint'] != fingerprint:
            details = {}
            cached = {'fingerprint': fingerprint, 'details': details, 'tables': calculate_rally_tables(
                snapshot, st.session_state.get('race_watch_service'),
                all_completed_stages=all_stages, notional_cars=notional, details=details)}
            st.session_state['race_watch_variant_cache'] = cached
        rows, details = cached['tables'].get(selected, []), cached['details']
    retrospective = False
    if not all_stages and selected == 1:
        # Streamlit drops a hidden widget's value; keep the choice in a plain key.
        st.session_state['race_watch_retro_ss1'] = st.session_state.get('race_watch_retro_pref', False)
        retrospective = st.toggle(
            'SS1 için sonraki etaplardan geriye dönük hesapla', key='race_watch_retro_ss1',
            on_change=lambda: st.session_state.update(
                race_watch_retro_pref=st.session_state['race_watch_retro_ss1']),
        )
    if retrospective:
        fingerprint = ('ss1-retro-v1', st.session_state.get('race_watch_fingerprint'), str(sorted(notional.items())))
        cached = st.session_state.get('race_watch_retro_cache')
        if not cached or cached['fingerprint'] != fingerprint:
            details = {}
            cached = {'fingerprint': fingerprint, 'details': details, 'rows': calculate_rally_tables(
                snapshot, retrospective_stage1=True, notional_cars=notional, details=details).get(1, [])}
            st.session_state['race_watch_retro_cache'] = cached
        rows, details = cached['rows'], cached['details']
        st.info('Geriye dönük SS1 hesabı açık. Pilotun SS1 sonrasındaki ilk 6 geçerli referans etabı '
                'km ve yüzde hesabında kullanılır; kullanılan etaplar tabloda gösterilir. '
                'SS1’de aynı sınıftan gerçek bir finiş gerekir. Süper ralli süreleri dışarıda kalır. '
                'Sonuçlar resmî derece değildir.')
    if not rows:
        st.info('Yarışmacı listesi bekleniyor. Veriler geldiğinde pilotlar otomatik eklenecek.')
        return
    order = st.radio('Sıralama', ['Start listesi', 'Kapı numarası'],
                     horizontal=True, key='race_watch_sort')
    rows = sort_stage_rows(rows, stage_map[selected],
                           by='car_number' if order == 'Kapı numarası' else 'start_list')
    if order == 'Start listesi' and not stage_map[selected].get('entrants'):
        st.caption('Bu etabın start listesi alınamadığından kapı numarasına göre sıralanıyor.')
    metrics = st.columns(3)
    metrics[0].metric('Yarışmacı', len(rows))
    metrics[1].metric('Hesaplanan', sum(row['Durum'] != 'Veri bekleniyor' for row in rows))
    metrics[2].metric('Gerçek derece', sum(row['Gerçek Derece'] != '—' for row in rows))
    st.caption(
        ('Km ve yüzde hesabı hedef etap dışındaki biten tüm etaplara ' if all_stages else
         'Km ve yüzde hesabı önceki etaplara ') + 've hedef etabın aynı sınıf bestine dayanır. '
        'Pilotun kendi ortalamasından belirgin sapan etaplar (4+ referansta) otomatik elenir. '
        'Saha Bazlı: sınıf bestine değil etabı bitiren tüm pilotlara dayanır, bu yüzden sınıfta tek araç '
        'olduğunda da hesaplanır. Üç ayrı hesabın (rakip eşleştirme, etap çevirme, saha modeli) ortasıdır. '
        'Saha Aralığı sorunsuz bir geçiş için %90 hedefli aralıktır; Saha Güveni A (dar aralık) ile '
        'D (geniş aralık, elle değerlendirin) arasındadır. '
        'Aynı Parkur: pilotun aynı parkurun diğer geçişindeki derecesi × kendi sınıfında iki geçişi de '
        'normal bitirenlerin hedef/diğer geçiş oranlarının ortancası. Notional işaretli dereceler hiçbir hesapta kullanılmaz. '
        'SS1 için isteğe bağlı geriye dönük hesap sonraki geçerli etapları kullanır. Baz Tahmin: etabı bitiren en hızlı sınıf rakibinin süresi × '
        'pilotun geçmiş ve bu yarıştaki oranı; ML sonucu değildir, ilk etapta da hesaplanır. '
        'Atanmış süper ralli süreleri hesaplara katılmaz. R işaretli pilotun gerçekten tamamladığı etaplar kullanılır. '
        'Bu tablo güncel veriye göre yeniden hesaplanır; etap öncesinde sabitlenmiş tahmin veya resmi karar değildir.'
    )
    frame = pd.DataFrame(rows)
    st.caption('Bir derecenin nasıl ve hangi derecelerden hesaplandığını görmek için pilotun satırını '
               'soldaki kutudan işaretleyin.')
    # The sort order is part of the key: a selection is a row position.
    event = st.dataframe(frame, hide_index=True, use_container_width=True, on_select='rerun',
                         selection_mode='single-row', key=f'race_watch_table_{selected}_{order}')
    picked_rows = [index for index in event.selection.rows if index < len(rows)]
    if picked_rows:
        pilot = rows[picked_rows[0]]['Pilot']
        st.markdown(f'#### Hesabın Açıklaması · SS{selected}')
        explanations = explain_methods(pilot, selected, **details.get((selected, pilot), {}))
        if explanations:
            render_method_explanations(explanations)
        else:
            st.info(f'{pilot} için bu etapta hesaplanmış derece yok.')
    st.download_button('Bu Etabı CSV İndir', frame.to_csv(index=False).encode('utf-8-sig'),
                       file_name=f"yaris_{snapshot['rally_id']}_ss{selected}{'_geriye_donuk' if retrospective else ''}.csv", mime='text/csv')
