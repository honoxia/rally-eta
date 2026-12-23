from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from streamlit.testing.v1 import AppTest
from src.scraper.rally_catalog import parse_rallies

HTML = '''<div class="card-body"><h5 class="card-title"><a href="/yaris/224/yarismadetay_front/">Eskişehir Rallisi</a></h5><p class="card-text">18/09/2026</p></div>
<div class="card-body"><h5 class="card-title"><a href="/yaris/217/yarismadetay_front/">Kapadokya Rallisi</a></h5><p class="card-text">21/08/2026</p></div>
<h5 class="card-title"><a href="https://evil.example/yaris/5/yarismadetay_front/">Bad</a></h5>'''


NEW_HTML = '''<article><div><h3 class="branch-race-name"><a class="stretched-link" href="/yaris/171/yarismadetay_front/">
 Kocaeli Rallisi </a></h3><div class="branch-race-date"><i></i><time datetime="2025-12-05"> 05.12.2025 </time></div></div>
<a href="/yaris/171/ralli_etap_sonuclari/">Sonuçlar</a></article><a href="/yaris/2025/ligdurumu_ralli/">Lig Durumu</a>'''


class RallyCatalogTests(unittest.TestCase):
    def test_redesigned_2026_page(self):
        self.assertEqual(parse_rallies(NEW_HTML), [{
            'id': 171, 'name': 'Kocaeli Rallisi', 'date': '05.12.2025',
            'url': 'https://www.tosfedsonuc.org.tr/yaris/171/ralli_etap_sonuclari/'}])

    def test_names_dates_canonical_results_links_and_untrusted_host(self):
        races = parse_rallies(HTML)
        self.assertEqual([r['id'] for r in races], [224, 217])
        self.assertEqual(races[0]['name'], 'Eskişehir Rallisi')
        self.assertEqual(races[0]['date'], '18/09/2026')
        self.assertEqual(races[0]['url'], 'https://www.tosfedsonuc.org.tr/yaris/224/ralli_etap_sonuclari/')

    def test_catalog_changes_only_draft_on_explicit_apply_and_preserves_on_error(self):
        original_path = sys.path[:]
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'segment'))
        self.addCleanup(lambda: sys.path.__setitem__(slice(None), original_path))
        app = AppTest.from_string("from shared.race_selection import race_picker\nrace_picker('test','draft_url','')")
        with patch('shared.race_selection.fetch_rallies', return_value=parse_rallies(HTML)) as fetch:
            app.run(); fetch.assert_not_called()
            app.button(key='test_list').click().run()
            url = parse_rallies(HTML)[0]['url']
            app.selectbox(key='test_choice').set_value(url).run()
            self.assertEqual(app.text_input(key='draft_url').value, '')
            app.button(key='test_apply').click().run()
            self.assertEqual(app.text_input(key='draft_url').value, url)
            fetch.side_effect = OSError('offline')
            app.button(key='test_list').click().run()
            self.assertFalse(app.exception)
            self.assertEqual(app.text_input(key='draft_url').value, url)
            self.assertEqual(app.selectbox(key='test_choice').value, url)


if __name__ == '__main__': unittest.main()
