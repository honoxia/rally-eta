from datetime import datetime
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from streamlit.testing.v1 import AppTest
from src.timing_watch.server import Watch


class TimingCheckUITests(unittest.TestCase):
    def setUp(self):
        self.old_path = sys.path[:]
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'segment'))
        self.addCleanup(lambda: sys.path.__setitem__(slice(None), self.old_path))
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        today = datetime.now().strftime('%d.%m.%Y')
        self.reader = Mock(return_value=dict(group='ÖE1/4 PO Maxima Neticeler', messages=[
            dict(id='test-id', meta=f'[11:23, {today}] Sender:', text='15, 10:01.7')]))
        self.official = Mock(return_value=dict(stage_number=1, stage_name='ÖE1 Test', results=[
            dict(car_number='#15', driver_name='Pilot', time_str='10:01:7', status='OK')]))
        self.watch = Watch(self.tmp.name, self.reader, self.official)
        self.patcher = patch('pages.timing_check.get_watch', return_value=self.watch)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)
        reader_patch = patch('pages.timing_check.read_messages', self.reader)
        reader_patch.start()
        platform_patch = patch('pages.timing_check.sys', Mock(platform='darwin'))
        platform_patch.start()
        self.addCleanup(platform_patch.stop)
        self.addCleanup(reader_patch.stop)

    def assert_healthy(self, app):
        self.assertFalse(app.exception, [item.message for item in app.exception])

    def start(self, app):
        app.checkbox(key='timing_auto').set_value(True)
        next(b for b in app.button if b.label.startswith('Takibi başlat')).click().run()
        self.watch.cycle()
        app.run()
        self.assert_healthy(app)

    def test_start_compare_error_recovery_refresh_pause(self):
        app = AppTest.from_string('from pages.timing_check import render\nrender()', default_timeout=30).run()
        self.assert_healthy(app)
        self.assertFalse(self.watch.running)
        self.start(app)
        self.assertEqual(app.metric[0].value, '1')
        self.assertIn('Dereceler OK', app.dataframe[0].value.iloc[0]['Durum'])
        self.reader.side_effect = RuntimeError('Safari izni gerekli')
        self.watch.cycle(); app.run()
        self.assertTrue(any('Safari izni' in warning.value for warning in app.warning))
        self.assertFalse(app.success)
        self.assertEqual(app.metric[0].value, '1')
        self.reader.side_effect = None
        self.official.return_value['results'][0]['time_str'] = '10:01:8'
        self.watch.cycle(); app.run()
        self.assertEqual(app.metric[1].value, '1')
        self.watch.wake.clear()
        app.button(key='timing_refresh').click().run()
        self.assertTrue(self.watch.wake.is_set())
        app.button(key='timing_pause').click().run()
        self.assertFalse(self.watch.running)
        self.assertTrue(any('duraklatıldı' in item.value for item in app.info))

    def test_navigation_keeps_watch_and_config_changes_do_not_reuse_old_stage(self):
        app = AppTest.from_string('''import streamlit as st
from pages.timing_check import render
page = st.radio('Sayfa', ['Derece Kontrolü', 'Tahminler'], key='test_page')
if page == 'Derece Kontrolü': render()
else: st.write('Tahminler')
''', default_timeout=30).run()
        self.start(app)
        app.radio(key='test_page').set_value('Tahminler').run()
        self.assertTrue(self.watch.running)
        self.watch.cycle()
        app.radio(key='test_page').set_value('Derece Kontrolü').run()
        self.assert_healthy(app)
        self.assertEqual(app.metric[0].value, '1')
        self.assertEqual(app.number_input(key='timing_stage').value, 1)
        app.number_input(key='timing_stage').set_value(4)
        next(b for b in app.button if b.label.startswith('Takibi başlat')).click().run()
        self.assertEqual(self.watch.config['stage'], 4)
        self.assertFalse(app.dataframe)

    def test_existing_live_race_selection_prefills_but_does_not_start_reader(self):
        app = AppTest.from_string('from pages.timing_check import render\nrender()', default_timeout=30)
        url = 'https://www.tosfedsonuc.org.tr/yaris/225/ralli_etap_sonuclari/'
        app.session_state['race_watch_url'] = url
        app.session_state['race_watch_stage'] = 3
        app.run()
        self.assert_healthy(app)
        self.assertEqual(app.text_input(key='timing_url').value, url)
        self.assertEqual(app.number_input(key='timing_stage').value, 3)
        self.assertFalse(self.watch.running)
        self.reader.assert_not_called()

    @patch('pages.timing_check.fetch_stage_options', return_value=[
        {'number': 1, 'name': 'ÖE1 Test'},
        {'number': 4, 'name': 'ÖE4 Maxima'},
        {'number': 7, 'name': 'ÖE7 Final'},
    ])
    def test_stage_catalog_lists_all_rally_stages_for_selection(self, fetch_stages):
        app = AppTest.from_string('from pages.timing_check import render\nrender()', default_timeout=30).run()
        app.button(key='timing_stage_load').click().run()
        self.assert_healthy(app)
        self.assertEqual(app.selectbox(key='timing_stage').options,
                         ['SS1 · ÖE1 Test', 'SS4 · ÖE4 Maxima', 'SS7 · ÖE7 Final'])
        app.selectbox(key='timing_stage').set_value(4).run()
        self.assertEqual(app.selectbox(key='timing_stage').value, 4)
        fetch_stages.assert_called_once()

    def test_manual_mode_does_not_change_results_without_request(self):
        app = AppTest.from_string('from pages.timing_check import render\nrender()', default_timeout=30).run()
        self.assertFalse(app.checkbox(key='timing_auto').value)
        next(b for b in app.button if b.label.startswith('Takibi başlat')).click().run()
        self.watch.cycle(); app.run()
        self.assertFalse(self.watch.running)
        before = app.dataframe[0].value.copy()
        self.official.return_value['results'][0]['time_str'] = '10:01:8'
        self.watch.cycle(); app.run()
        self.assertEqual(self.official.call_count, 1)
        self.assertTrue(app.dataframe[0].value.equals(before))
        app.button(key='timing_refresh').click().run()
        self.watch.cycle(); app.run()
        self.assertEqual(app.metric[1].value, '1')

    def test_shared_group_window_and_stage_mismatch(self):
        from datetime import time
        app = AppTest.from_string('from pages.timing_check import render\nrender()', default_timeout=30).run()
        app.text_input(key='timing_group').set_value('ÖE 7-10 Evofone Neticeler')
        app.number_input(key='timing_stage').set_value(7)
        app.time_input(key='timing_since').set_value(time(10))
        app.time_input(key='timing_until').set_value(time(14))
        next(b for b in app.button if b.label.startswith('Takibi başlat')).click().run()
        self.assert_healthy(app)
        self.assertEqual(self.watch.config['stage'], 7)
        self.assertTrue(self.watch.config['until'].endswith('T14:00'))
        app.number_input(key='timing_stage').set_value(11)
        next(b for b in app.button if b.label.startswith('Takibi başlat')).click().run()
        self.assertTrue(any('ÖE11' in error.value for error in app.error))
        self.assertEqual(self.watch.config['stage'], 7)


if __name__ == '__main__':
    unittest.main()
