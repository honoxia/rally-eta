from contextlib import closing
from copy import deepcopy
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from streamlit.testing.v1 import AppTest

from src.data.master_schema import apply_master_schema
from src.prediction.live_rally import calculate_rally_tables, sort_stage_rows
from src.prediction.prediction_service import PredictionService


URL = 'https://www.tosfedsonuc.org.tr/yaris/224/ralli_etap_sonuclari/'


def fixture():
    return {
        'rally_id': 224, 'rally_name': 'Test Rallisi', 'surface': 'gravel',
        'entrants': [{'driver_name': name, 'car_number': str(i), 'car_class': 'K3'}
                     for i, name in enumerate(['Pilot A', 'Pilot B', 'Pilot C'], 1)],
        'stages': [
            {'stage_number': 1, 'stage_name': 'Orman', 'stage_length_km': 10,
             'results': [
                 {'driver_name': 'Pilot A', 'car_class': 'K3', 'time_str': '11:00:000'},
                 {'driver_name': 'Pilot B', 'car_class': 'K3', 'time_str': '10:00:000'},
             ]},
            {'stage_number': 2, 'stage_name': 'Tepe', 'stage_length_km': 10,
             'results': [{'driver_name': 'Pilot B', 'car_class': 'K3', 'time_str': '09:00:000'}]},
            {'stage_number': 3, 'stage_name': 'Göl', 'stage_length_km': 12, 'results': []},
        ],
    }


class LiveCalculationTests(unittest.TestCase):
    def test_start_order_is_leg_specific_and_door_number_fallback_is_numeric(self):
        rally = fixture()
        for entry, number in zip(rally['entrants'], [10, 2, 1]):
            entry['car_number'] = number
        rally['stages'][0]['entrants'] = deepcopy(rally['entrants'])
        rally['stages'][1]['entrants'] = deepcopy(rally['entrants'][::-1])
        original = deepcopy(rally)
        tables = calculate_rally_tables(rally)
        self.assertEqual([r['No'] for r in tables[1]], [10, 2, 1])
        self.assertEqual([r['No'] for r in tables[2]], [1, 2, 10])
        self.assertEqual([r['No'] for r in tables[3]], [1, 2, 10])
        self.assertEqual(rally, original)
        sorted_rows = sort_stage_rows(tables[1], rally['stages'][0], by='car_number')
        self.assertEqual([r['No'] for r in sorted_rows], [1, 2, 10])
        self.assertEqual([r['No'] for r in tables[1]], [10, 2, 1])
        self.assertEqual(sorted(sorted_rows, key=lambda r: r['Pilot']),
                         sorted(tables[1], key=lambda r: r['Pilot']))
        self.assertEqual([r['No'] for r in sort_stage_rows(
            [{'No': '#10R'}, {'No': '#2'}, {'No': '—'}], {})], ['#2', '#10R', '—'])

    def test_same_course_uses_class_median_pass_ratio_and_skips_notional_times(self):
        def result(name, number, time_str):
            return {'driver_name': name, 'car_number': f'#{number}', 'car_class': 'K3', 'time_str': time_str}
        rally = {
            'rally_id': 1, 'rally_name': 'Test', 'entrants': [],
            'stages': [
                {'stage_number': 1, 'stage_name': 'ÖE1 - TEPE - 1 - 10km', 'stage_length_km': 10,
                 'results': [result('B', 2, '09:00:000'), result('D', 4, '10:00:000')]},
                {'stage_number': 2, 'stage_name': 'ÖE2 - TEPE - 2 - 10km', 'stage_length_km': 10,
                 'results': [result('A', 1, '11:00:000'), result('B', 2, '10:00:000'),
                             result('D', 4, '10:00:000')]},
            ],
        }
        row = lambda tables: next(r for r in tables[1] if r['Pilot'] == 'A')
        mixed = row(calculate_rally_tables(rally, all_completed_stages=True))
        self.assertEqual(mixed['Aynı Parkur'], '10:27:000')
        clean = row(calculate_rally_tables(rally, all_completed_stages=True, notional_cars={1: ['4']}))
        self.assertEqual(clean['Aynı Parkur'], '09:54:000')
        self.assertIn('× 0.9000 (K3 ortancası, 1 pilot)', clean['Aynı Parkur Hesabı'])
        self.assertEqual(row(calculate_rally_tables(rally))['Aynı Parkur'], '—')
        d = next(r for r in calculate_rally_tables(rally, notional_cars={1: ['#4']})[1] if r['Pilot'] == 'D')
        self.assertEqual(d['Gerçek Derece'], '10:00:000')
        self.assertIn('notional', d['Açıklama'])

    def test_course_key_pairs_passes_of_the_same_course_only(self):
        from src.prediction.live_rally import _course_key
        key = lambda name, km: _course_key({'stage_name': name, 'stage_length_km': km})
        self.assertEqual(key('ÖE5 - SARDUNYA SSS - 3.13km', 3.13), key('ÖE10 - SARDUNYA - 3.13km', 3.13))
        self.assertEqual(key('ÖE2 - YÜCE OTO - 1 - 12.51km', 12.51), key('ÖE4 - YÜCE OTO - 2 - 12.51km', 12.51))
        self.assertNotEqual(key('ÖE2 - YÜCE OTO - 1 - 12.51km', 12.51), key('ÖE6 - YÜCE OTO - 1 - 9.41km', 9.41))
        self.assertIsNone(key('ÖE3', None))

    def test_results_match_start_list_by_door_number_when_names_differ(self):
        rally = fixture()
        for stage in rally['stages']:
            stage['entrants'] = deepcopy(rally['entrants'])
            for result in stage['results']:
                result['car_number'] = '#' + str(1 + ['Pilot A', 'Pilot B'].index(result['driver_name']))
        rally['stages'][0]['results'][0]['driver_name'] = 'PILOT A'
        rally['stages'][1]['entrants'][0]['driver_name'] = 'Pilot A.'
        original = deepcopy(rally)
        tables = calculate_rally_tables(rally)
        self.assertEqual(rally, original)
        self.assertEqual(len(tables[2]), 3)
        row = next(r for r in tables[2] if r['No'] == '1')
        self.assertEqual(row['Pilot'], 'Pilot A')
        self.assertEqual(row['Durum'], 'Hesaplandı')
        self.assertEqual(row['Km Bazlı'], '10:00:000')
        self.assertEqual(next(r for r in tables[1] if r['No'] == '1')['Gerçek Derece'], '11:00:000')

    def test_retrospective_ss1_requires_opt_in_and_keeps_other_stages_unchanged(self):
        rally = fixture()
        rally['stages'][0]['results'][0]['status'] = 'SUPER_RALLY'
        rally['stages'][1]['results'].append(dict(
            driver_name='Pilot A', car_class='K3', time_str='10:00:000'))
        original = deepcopy(rally)
        normal = calculate_rally_tables(rally)
        retrospective = calculate_rally_tables(rally, retrospective_stage1=True)
        self.assertEqual(normal[1][0]['Referans'], 0)
        row = retrospective[1][0]
        self.assertEqual(row['Km Bazlı'], '11:00:000')
        self.assertEqual(row['Yüzde Bazlı'], '11:06:667')
        self.assertEqual(row['Durum'], 'Geriye dönük hesap')
        self.assertEqual(row['Referans'], 1)
        self.assertEqual(row['Kullanılan Etaplar'], 'SS2: Tepe')
        self.assertEqual(row['Gerçek Derece'], '—')
        self.assertEqual(row['Süper Ralli Derecesi'], '11:00:000')
        self.assertEqual(row['Baz Tahmin'], '—')
        self.assertEqual(retrospective[2], normal[2])
        self.assertEqual(retrospective[3], normal[3])
        self.assertEqual(rally, original)
        rally['stages'][1]['results'][-1]['status'] = 'SUPER_RALLY'
        missing = calculate_rally_tables(rally, retrospective_stage1=True)[1][0]
        self.assertEqual(missing['Km Bazlı'], '—')
        self.assertIn('sonrasında', missing['Açıklama'])
        rally['stages'][1]['results'][-1]['status'] = 'OK'
        rally['stages'][0]['results'][1]['status'] = 'SUPER_RALLY'
        self.assertIn('best derece henüz yok',
                      calculate_rally_tables(rally, retrospective_stage1=True)[1][0]['Açıklama'])

    def test_later_leg_entrant_does_not_inflate_earlier_stage_count_or_best(self):
        rally = fixture()
        day1 = deepcopy(rally['entrants'][:2])
        for stage in rally['stages'][:2]:
            stage['entrants'] = deepcopy(day1)
        # Later-stage queue metadata already made this driver visible globally.
        rally['stages'][0]['results'].append(dict(
            driver_name='Pilot C', car_class='K3', time_str='01:00:000'))
        rally['stages'][2]['entrants'] = deepcopy(rally['entrants'])
        tables = calculate_rally_tables(rally)
        self.assertEqual([r['Pilot'] for r in tables[1]], ['Pilot A', 'Pilot B'])
        self.assertEqual(len(tables[2]), 2)
        self.assertEqual(len(tables[3]), 3)
        self.assertEqual(tables[2][0]['Km Bazlı'], '10:00:000')
        self.assertEqual(tables[2][0]['Yüzde Bazlı'], '09:54:000')

    def test_all_stages_and_entrants_with_no_future_reference_leakage(self):
        rally = fixture()
        original = deepcopy(rally)
        tables = calculate_rally_tables(rally)
        self.assertEqual(rally, original)
        self.assertEqual(list(tables), [1, 2, 3])
        self.assertTrue(all(len(rows) == 3 for rows in tables.values()))
        self.assertEqual(tables[1][0]['Durum'], 'Veri bekleniyor')
        self.assertEqual(tables[2][0]['Km Bazlı'], '10:00:000')
        self.assertEqual(tables[2][0]['Yüzde Bazlı'], '09:54:000')
        self.assertEqual(tables[2][0]['Gerçek Derece'], '—')
        self.assertEqual(tables[2][2]['Durum'], 'Veri bekleniyor')
        self.assertEqual(tables[3][0]['Durum'], 'Veri bekleniyor')
        rally['stages'][2]['results'] = [{'driver_name': 'Pilot A', 'car_class': 'K3', 'time_str': '30:00:000'}]
        self.assertEqual(calculate_rally_tables(rally)[2], tables[2])

    def test_new_and_corrected_times_recalculate_every_affected_stage(self):
        rally = fixture()
        rally['stages'][2]['results'] = [{'driver_name': 'Pilot B', 'car_class': 'K3', 'time_str': '12:00:000'}]
        before = calculate_rally_tables(rally)
        rally['stages'][0]['results'][0]['time_str'] = '10:30:000'
        after = calculate_rally_tables(rally)
        self.assertNotEqual(before[2][0]['Km Bazlı'], after[2][0]['Km Bazlı'])
        self.assertNotEqual(before[3][0]['Km Bazlı'], after[3][0]['Km Bazlı'])

    def test_dnf_time_cannot_become_a_reference(self):
        rally = fixture()
        rally['stages'][0]['results'][0]['status'] = 'DNF'
        row = calculate_rally_tables(rally)[2][0]
        self.assertEqual(row['Km Bazlı'], '—')
        self.assertEqual(row['Referans'], 0)

    def test_super_rally_not_a_reference_or_actual_but_normal_later_stage_is(self):
        for marker in ({'status': 'SUPER_RALLY'}, {'is_super_rally': True}, {'car_number': '#17R'}):
            with self.subTest(marker=marker):
                rally = fixture()
                rally['stages'][0]['results'][0].update(marker, time_seconds=660)
                rally['stages'][1]['results'].append(
                    dict(driver_name='Pilot A', car_class='K3', time_str='10:00:000', status='OK'))
                rally['stages'][2]['results'].append(
                    dict(driver_name='Pilot B', car_class='K3', time_str='12:00:000'))
                service = Mock()
                service.predict_live_stage.return_value = {'predicted_time_seconds': 700}
                original = deepcopy(rally)
                tables = calculate_rally_tables(rally, service)
                pilot_rows = {n: next(r for r in rows if r['Pilot'] == 'Pilot A')
                              for n, rows in tables.items()}
                self.assertEqual(rally, original)
                self.assertEqual(pilot_rows[1]['Gerçek Derece'], '—')
                self.assertEqual(pilot_rows[1]['Süper Ralli Derecesi'], '11:00:000')
                self.assertEqual(pilot_rows[2]['Referans'], 0)
                self.assertEqual(pilot_rows[2]['Baz Tahmin'], '—')
                self.assertEqual(pilot_rows[3]['Referans'], 1)
                self.assertEqual(pilot_rows[3]['Km Bazlı'], '13:12:000')
                self.assertIn('Süper ralli dereceleri hesap dışında: SS1', pilot_rows[3]['Açıklama'])
                for call in service.predict_live_stage.call_args_list:
                    excluded = call.kwargs['rally_data']['stages'][0]['results'][0]
                    self.assertEqual(excluded['time_str'], '')
                    self.assertIsNone(excluded['time_seconds'])

    def test_late_super_rally_flag_removes_previously_used_reference(self):
        rally = fixture()
        self.assertEqual(calculate_rally_tables(rally)[2][0]['Referans'], 1)
        rally['stages'][0]['results'][0]['status'] = 'SUPER_RALLY'
        self.assertEqual(calculate_rally_tables(rally)[2][0]['Referans'], 0)

    def test_baseline_uses_read_only_prediction_without_saving_decisions(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / 'test.db')
            apply_master_schema(path)
            service = PredictionService(path)
            tables = calculate_rally_tables(fixture(), service)
            self.assertNotEqual(tables[3][0]['Baz Tahmin'], '—')
            self.assertEqual(tables[1][0]['Baz Tahmin'], '—')
            self.assertEqual(tables[3][2]['Baz Tahmin'], '—')
            with closing(sqlite3.connect(path)) as conn:
                self.assertEqual(conn.execute('SELECT COUNT(*) FROM prediction_log').fetchone()[0], 0)
                self.assertEqual(conn.execute('SELECT COUNT(*) FROM operation_decisions').fetchone()[0], 0)


    def test_direct_live_prediction_filters_super_rally_before_momentum(self):
        rally = fixture()
        rally['stages'][0]['results'][0].update(status='SUPER_RALLY', time_seconds=660)
        original = deepcopy(rally)
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / 'test.db')
            apply_master_schema(path)
            with patch('src.prediction.prediction_service.RallyMomentumAnalyzer') as analyzer:
                analyzer.return_value.calculate_momentum_from_live_data.return_value = {
                    'momentum_factor': 1.0, 'stages_analyzed': 0, 'status': 'No history'}
                PredictionService(path).predict_live_stage(
                    rally, 'Pilot A', 'K3', 2, log_prediction=False)
                sent = analyzer.return_value.calculate_momentum_from_live_data.call_args.kwargs['stages_data']
                self.assertEqual([r['driver_name'] for r in sent[0]['results']], ['Pilot B'])
        self.assertEqual(rally, original)


class LiveDashboardTests(unittest.TestCase):
    def setUp(self):
        original_path = sys.path[:]
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'segment'))
        self.addCleanup(lambda: sys.path.__setitem__(slice(None), original_path))

    def test_sort_selection_reorders_loaded_results_without_refresh(self):
        rally = fixture()
        rally['stages'][0]['entrants'] = deepcopy(rally['entrants'][::-1])
        app = AppTest.from_string('from pages.live_rally import render\nrender()', default_timeout=30)
        with patch('src.scraper.tosfed_sonuc_scraper.TOSFEDSonucScraper.fetch_live_snapshot', return_value=rally) as fetch, patch(
            'pages.live_rally.get_prediction_service', return_value=None):
            app.run()
            app.text_input(key='race_watch_input').set_value(URL).run()
            app.button(key='race_watch_start').click().run()
            self.assertEqual(app.radio(key='race_watch_sort').value, 'Start listesi')
            self.assertEqual(list(app.dataframe[0].value['No']), ['3', '2', '1'])
            app.radio(key='race_watch_sort').set_value('Kapı numarası').run()
            self.assertFalse(app.exception)
            self.assertEqual(list(app.dataframe[0].value['No']), ['1', '2', '3'])
            self.assertEqual(fetch.call_count, 1)
            self.assertFalse(app.toggle(key='race_watch_enabled').value)
            app.radio(key='race_watch_sort').set_value('Start listesi').run()
            self.assertEqual(list(app.dataframe[0].value['No']), ['3', '2', '1'])

    def test_ss1_retrospective_toggle_uses_loaded_data_and_preserves_default_tables(self):
        rally = fixture()
        rally['stages'][1]['results'].append(dict(
            driver_name='Pilot A', car_class='K3', time_str='10:00:000'))
        app = AppTest.from_string('from pages.live_rally import render\nrender()', default_timeout=30)
        with patch('src.scraper.tosfed_sonuc_scraper.TOSFEDSonucScraper.fetch_live_snapshot', return_value=rally) as fetch, patch(
            'pages.live_rally.get_prediction_service', return_value=None):
            app.run()
            app.text_input(key='race_watch_input').set_value(URL).run()
            app.button(key='race_watch_start').click().run()
            self.assertTrue(app.toggle(key='race_watch_all_stages').value)
            first = app.dataframe[0].value.iloc[0]
            self.assertEqual((first['Durum'], first['Km Bazlı'], first['Kullanılan Etaplar']),
                             ('Hesaplandı', '11:00:000', 'SS2: Tepe'))
            app.toggle(key='race_watch_all_stages').set_value(False).run()
            self.assertFalse(app.toggle(key='race_watch_retro_ss1').value)
            self.assertEqual(app.dataframe[0].value.iloc[0]['Referans'], 0)
            app.toggle(key='race_watch_retro_ss1').set_value(True).run()
            self.assertFalse(app.exception)
            self.assertEqual(app.dataframe[0].value.iloc[0]['Durum'], 'Geriye dönük hesap')
            self.assertEqual(app.dataframe[0].value.iloc[0]['Km Bazlı'], '11:00:000')
            self.assertEqual(fetch.call_count, 1)
            app.toggle(key='race_watch_retro_ss1').set_value(False).run()
            self.assertEqual(app.dataframe[0].value.iloc[0]['Referans'], 0)
            self.assertFalse(app.toggle(key='race_watch_enabled').value)
            app.toggle(key='race_watch_retro_ss1').set_value(True).run()
            app.selectbox(key='race_watch_stage').set_value(2).run()
            self.assertEqual(app.dataframe[0].value.iloc[0]['Durum'], 'Hesaplandı')
            app.selectbox(key='race_watch_stage').set_value(1).run()
            self.assertTrue(app.toggle(key='race_watch_retro_ss1').value)
            changed = deepcopy(rally)
            changed['stages'][1]['results'][-1]['time_str'] = '10:30:000'
            fetch.return_value = changed
            app.button(key='race_watch_refresh').click().run()
            self.assertEqual(app.dataframe[0].value.iloc[0]['Km Bazlı'], '11:30:000')
            app.text_input(key='race_watch_input').set_value(URL.replace('/224/', '/225/')).run()
            app.button(key='race_watch_start').click().run()
            self.assertFalse(app.exception)
            self.assertFalse(app.toggle(key='race_watch_retro_ss1').value)

    def test_start_select_refresh_pause_and_recover(self):
        app = AppTest.from_string('from pages.operations import render\nrender()', default_timeout=30)
        service = Mock()
        service.predict_live_stage.return_value = {'predicted_time_seconds': 650}
        with patch('src.scraper.tosfed_sonuc_scraper.TOSFEDSonucScraper.fetch_live_snapshot', return_value=fixture()) as fetch, patch(
            'pages.live_rally.get_prediction_service', return_value=service
        ):
            app.run()
            self.assertFalse(app.exception)
            self.assertFalse(app.selectbox)
            app.text_input(key='race_watch_input').set_value(URL).run()
            app.button(key='race_watch_start').click().run()
            self.assertFalse(app.exception)
            fetch.assert_called_once_with(URL)
            self.assertEqual(len(app.selectbox), 1)  # No pilot selector or calculate button.
            self.assertEqual(app.selectbox(key='race_watch_stage').value, 1)
            app.selectbox(key='race_watch_stage').set_value(2).run()
            self.assertEqual(len(app.dataframe[0].value), 3)
            self.assertEqual(app.dataframe[0].value.iloc[0]['Km Bazlı'], '10:00:000')
            calls = service.predict_live_stage.call_count
            self.assertEqual(fetch.call_count, 1)
            self.assertFalse(app.toggle(key='race_watch_enabled').value)
            app.button(key='race_watch_refresh').click().run()
            self.assertEqual(fetch.call_count, 2)
            self.assertEqual(service.predict_live_stage.call_count, calls)  # Unchanged snapshot.
            changed = fixture()
            changed['stages'][0]['results'][0]['time_str'] = '10:30:000'
            fetch.return_value = changed
            app.toggle(key='race_watch_enabled').set_value(True).run()
            # Simulate the next timer tick, without any calculate button.
            app.session_state['race_watch_attempt'] = 0
            app.run()
            self.assertEqual(app.selectbox(key='race_watch_stage').value, 2)
            self.assertEqual(app.dataframe[0].value.iloc[0]['Km Bazlı'], '09:30:000')
            fetch.side_effect = OSError('offline')
            app.button(key='race_watch_refresh').click().run()
            self.assertFalse(app.exception)
            self.assertTrue(any('son başarılı' in item.value for item in app.warning))
            self.assertEqual(app.dataframe[0].value.iloc[0]['Km Bazlı'], '09:30:000')
            app.toggle(key='race_watch_enabled').set_value(False).run()
            count = fetch.call_count
            app.session_state['race_watch_attempt'] = 0
            app.run()
            self.assertEqual(fetch.call_count, count)
            fetch.side_effect = None
            app.button(key='race_watch_refresh').click().run()
            self.assertFalse(app.exception)
            self.assertFalse(app.warning)

    def test_not_started_rally_retries_and_fills_table_automatically(self):
        app = AppTest.from_string('from pages.live_rally import render\nrender()', default_timeout=30)
        empty = {**fixture(), 'stages': [], 'entrants': []}
        with patch('src.scraper.tosfed_sonuc_scraper.TOSFEDSonucScraper.fetch_live_snapshot', return_value=empty) as fetch, patch(
            'pages.live_rally.get_prediction_service', return_value=None
        ):
            app.run()
            app.text_input(key='race_watch_input').set_value(URL).run()
            app.button(key='race_watch_start').click().run()
            self.assertFalse(app.exception)
            self.assertTrue(any('henüz yayımlanmamış' in item.value for item in app.info))
            fetch.return_value = fixture()
            app.toggle(key='race_watch_enabled').set_value(True).run()
            app.session_state['race_watch_attempt'] = 0
            app.run()
            self.assertFalse(app.exception)
            self.assertEqual(len(app.dataframe[0].value), 3)

    def test_navigation_preserves_selection_and_never_enables_updates(self):
        app = AppTest.from_string('''import streamlit as st
page=st.radio('Page',['Race','Timing'],key='page')
if page=='Race':
 from pages.operations import render
 render()
else: st.write('Timing')
''', default_timeout=30)
        with patch('src.scraper.tosfed_sonuc_scraper.TOSFEDSonucScraper.fetch_live_snapshot', return_value=fixture()) as fetch, patch(
            'pages.live_rally.get_prediction_service', return_value=None
        ):
            app.run()
            app.text_input(key='race_watch_input').set_value(URL).run()
            app.button(key='race_watch_start').click().run()
            app.selectbox(key='race_watch_stage').set_value(2).run()
            before = app.dataframe[0].value.copy()
            for _ in range(2):
                app.radio(key='page').set_value('Timing').run()
                app.session_state['race_watch_attempt'] = 0
                app.radio(key='page').set_value('Race').run()
                self.assertFalse(app.exception)
                self.assertEqual(app.text_input(key='race_watch_input').value, URL)
                self.assertEqual(app.selectbox(key='race_watch_stage').value, 2)
                self.assertFalse(app.toggle(key='race_watch_enabled').value)
                self.assertTrue(app.dataframe[0].value.equals(before))
                self.assertEqual(fetch.call_count, 1)

    def test_failed_new_race_keeps_previous_table_and_stage(self):
        app = AppTest.from_string('from pages.live_rally import render\nrender()', default_timeout=30)
        with patch('src.scraper.tosfed_sonuc_scraper.TOSFEDSonucScraper.fetch_live_snapshot', return_value=fixture()) as fetch, patch(
            'pages.live_rally.get_prediction_service', return_value=None
        ):
            app.run(); app.text_input(key='race_watch_input').set_value(URL).run()
            app.button(key='race_watch_start').click().run()
            app.selectbox(key='race_watch_stage').set_value(2).run()
            before = app.dataframe[0].value.copy()
            app.text_input(key='race_watch_input').set_value(URL.replace('224', '217')).run()
            self.assertEqual(fetch.call_count, 1)
            fetch.side_effect = OSError('offline')
            app.button(key='race_watch_start').click().run()
            self.assertFalse(app.exception)
            self.assertEqual(app.session_state['race_watch_url'], URL)
            self.assertEqual(app.selectbox(key='race_watch_stage').value, 2)
            self.assertTrue(app.dataframe[0].value.equals(before))


if __name__ == '__main__':
    unittest.main()
