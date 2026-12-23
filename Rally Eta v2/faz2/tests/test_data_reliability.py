"""Regression tests: complete downloads, corrected times and shared lookups."""

import json
import re
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock, patch

import requests

from src.data.master_schema import apply_master_schema
from src.data.results_merge import save_scraped_results
from src.prediction.live_rally import calculate_rally_tables
from src.prediction.prediction_service import PredictionService
from src.scraper.tosfed_sonuc_scraper import StageFetchError, TOSFEDSonucScraper


URL = 'https://www.tosfedsonuc.org.tr/yaris/224/ralli_etap_sonuclari/'


def stage_page(number, rows=True):
    row = ('<tr><td>1</td><td>#7</td><td>Pilot A</td><td>TUR</td><td>K3</td>'
           '<td>Team</td><td>10:12:3</td><td></td></tr>') if rows else ''
    buttons = ''.join(f'<a id="et{n}">{n}</a>' for n in range(1, 8))
    return (f'<title>E{number} - TOSFED</title><h1>Test Rallisi</h1>{buttons}<table><thead><tr>'
            f'<th colspan="8">ÖE-{number} Test - 10km</th></tr></thead><tbody>{row}</tbody></table>')


def fake_site(empty=(), broken=(), fail_times=99):
    failures = {}

    def get(url, **_kwargs):
        match = re.search(r'etp=(\d+)', url)
        number = int(match[1]) if match else 1
        if match and number in broken and failures.get(number, 0) < fail_times:
            failures[number] = failures.get(number, 0) + 1
            raise requests.Timeout('slow')
        return Mock(status_code=200, content=stage_page(number, number not in empty).encode())
    return get


class CompleteDownloadTests(unittest.TestCase):
    def fetch(self, **site):
        scraper = TOSFEDSonucScraper()
        with patch.object(scraper.session, 'get', side_effect=fake_site(**site)):
            return scraper.fetch_rally_from_url(URL)

    def test_failed_stage_rejects_the_rally_instead_of_dropping_the_stage(self):
        with self.assertRaisesRegex(StageFetchError, 'SS3'):
            self.fetch(broken=(3,))

    def test_one_time_failure_is_retried(self):
        data = self.fetch(broken=(3,), fail_times=1)
        self.assertEqual([s['stage_number'] for s in data['stages']], list(range(1, 8)))

    def test_cancelled_stages_do_not_hide_later_ones(self):
        data = self.fetch(empty=(2, 3, 4, 5))
        self.assertEqual([s['stage_number'] for s in data['stages']], [1, 6, 7])

    def test_live_snapshot_uses_small_pages_only_when_the_start_list_is_known(self):
        starters = ('<table><tr><th>Sıra</th><th>No</th><th>Pilot</th><th>Co-Pilot</th><th>Uyruk</th><th>S/K</th></tr>'
                    '<tr><td>1</td><td>7</td><td>Pilot A</td><td>Co</td><td>TUR</td><td>K3</td></tr>'
                    '<tr><td>2</td><td>8</td><td>Pilot B</td><td>Co</td><td>TUR</td><td>K3</td></tr></table>')
        link = '<a href="/yaris/224/1/startlist_ralli_gun1_print/">Start</a>'
        for has_list, missing_print in ((True, False), (True, True), (False, False)):
            with self.subTest(has_list=has_list, missing_print=missing_print):
                site, urls = fake_site(), []

                def main_get(url, **_kwargs):
                    html = starters if 'startlist' in url else stage_page(1) + (link if has_list else '')
                    return Mock(status_code=200, content=html.encode())

                def stage_get(url, **kwargs):
                    urls.append(url)
                    if missing_print and '_print/' in url:
                        return Mock(status_code=404, content=b'')
                    return site(url)

                scraper = TOSFEDSonucScraper()
                with patch.object(scraper.session, 'get', side_effect=main_get), patch(
                        'src.scraper.tosfed_sonuc_scraper.requests.get', side_effect=stage_get):
                    data = scraper.fetch_live_snapshot(URL)
                self.assertEqual([len(s['results']) for s in data['stages']], [1] * 7)
                self.assertEqual(any('_print/' in url for url in urls), has_list)

    def test_surface_is_found_from_the_rally_name(self):
        scraper = TOSFEDSonucScraper()
        for name, surface in (('Bodrum Rallisi', 'asphalt'), ('50. YEŞİL BURSA RALLİSİ', 'asphalt'),
                              ('İSTANBUL RALLİSİ', 'gravel'), ('Eskişehir Rallisi', 'gravel'),
                              ('SARIKAMIŞ RALLİSİ', 'snow'), ('Bilinmeyen Ralli', 'gravel')):
            with self.subTest(name=name):
                self.assertEqual(scraper._determine_surface(name), surface)


class DatabaseCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = str(Path(self.tmp.name) / 'test.db')
        apply_master_schema(self.db)

    def rows(self, sql, *params):
        with closing(sqlite3.connect(self.db)) as conn:
            return conn.execute(sql, params).fetchall()


def result(car, name, seconds, **extra):
    return {'result_id': f'171_ss1_{car}', 'rally_id': '171', 'rally_name': 'Test', 'stage_number': 1,
            'stage_name': 'SS1', 'stage_length_km': 10.0, 'car_number': car, 'driver_name': name,
            'car_class': '2', 'time_str': str(seconds), 'time_seconds': float(seconds), 'diff_str': '',
            'diff_seconds': 0, 'surface': 'asphalt', 'status': 'OK', **extra}


class SaveScrapedResultsTests(DatabaseCase):
    def test_new_results_are_linked_to_drivers_immediately(self):
        summary = save_scraped_results(self.db, [result('1', 'Ali Veli', 300), result('2', 'Can Er', 330)])
        self.assertEqual(summary, {'inserted': 2, 'updated': 0, 'unchanged': 0, 'conflicts': 0})
        self.assertEqual(self.rows('SELECT driver_id, stage_id, ratio_to_class_best FROM stage_results '
                                   'ORDER BY result_id'),
                         [('drv_ali-veli', '171_ss1', 1.0), ('drv_can-er', '171_ss1', 1.1)])
        self.assertEqual(PredictionService(self.db)._calculate_baseline('drv_can-er')['baseline_ratio'], 1.1)

    def test_correction_updates_time_and_ratios_but_keeps_history_and_surface(self):
        save_scraped_results(self.db, [result('1', 'Ali Veli', 300), result('2', 'Can Er', 330)])
        summary = save_scraped_results(self.db, [
            result('1', 'Ali Veli', 320, surface='gravel'), result('2', 'Can Er', 330, surface='gravel'),
            result('3', 'Yeni Pilot', 275)])
        self.assertEqual(summary, {'inserted': 1, 'updated': 1, 'unchanged': 1, 'conflicts': 0})
        self.assertEqual(self.rows('SELECT time_seconds, class_position, surface FROM stage_results '
                                   "WHERE car_number IN ('1', '2') ORDER BY car_number"),
                         [(320.0, 2, 'asphalt'), (330.0, 3, 'asphalt')])
        self.assertAlmostEqual(self.rows("SELECT ratio_to_class_best FROM stage_results WHERE car_number='2'")[0][0], 1.2)
        kind, status, payload = self.rows('SELECT conflict_type, status, master_payload FROM merge_conflicts')[0]
        self.assertEqual((kind, status), ('scrape_correction', 'applied'))
        self.assertEqual(json.loads(payload)['row']['time_seconds'], 300.0)

    def test_reimport_matches_old_restart_and_hash_numbers_without_duplicates(self):
        save_scraped_results(self.db, [result('1', 'Ali Veli', 300)])
        with closing(sqlite3.connect(self.db)) as conn:
            conn.execute("UPDATE stage_results SET result_id = '171_ss1_1R', car_number = '1R'")
            conn.commit()
        summary = save_scraped_results(self.db, [result('#1', 'ALİ VELİ', 300, status='SUPER_RALLY')])
        self.assertEqual((summary['inserted'], summary['updated']), (0, 1))
        self.assertEqual(self.rows('SELECT car_number, status FROM stage_results'), [('1R', 'SUPER_RALLY')])

    def test_empty_time_and_other_driver_never_replace_a_valid_result(self):
        save_scraped_results(self.db, [result('1', 'Ali Veli', 300)])
        self.assertEqual(save_scraped_results(self.db, [result('1', 'Ali Veli', 0)])['unchanged'], 1)
        self.assertEqual(save_scraped_results(self.db, [result('1', 'Baska Pilot', 290)])['conflicts'], 1)
        self.assertEqual(self.rows('SELECT driver_name, time_seconds FROM stage_results'), [('Ali Veli', 300.0)])

    def test_failure_leaves_the_database_unchanged(self):
        save_scraped_results(self.db, [result('1', 'Ali Veli', 300)])
        with patch('src.data.results_merge.recompute_stage_results_derived', side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                save_scraped_results(self.db, [result('1', 'Ali Veli', 310), result('2', 'Can Er', 330)])
        self.assertEqual(self.rows('SELECT time_seconds FROM stage_results'), [(300.0,)])


class PredictionReliabilityTests(DatabaseCase):
    def test_prediction_compared_too_early_is_matched_when_the_result_arrives(self):
        service = PredictionService(self.db)
        driver = service.resolve_driver(driver_name='Ali Veli')['driver_id']
        service.log_prediction('r', '171', '171_ss1', driver, 300, 50, False, [], 'test')
        self.assertEqual(service.compare_predictions_with_live_stage('171', 1, [])['missing_actual_count'], 1)
        finish = {'driver_name': 'Ali Veli', 'time_str': '05:10:0'}
        assigned = service.compare_predictions_with_live_stage('171', 1, [{**finish, 'status': 'SUPER_RALLY'}])
        self.assertEqual(assigned['matched_count'], 0)
        self.assertEqual(service.compare_predictions_with_live_stage('171', 1, [finish])['matched_count'], 1)
        self.assertEqual(self.rows('SELECT comparison_status, actual_time FROM prediction_log'), [('matched', 310.0)])

    def test_shared_lookups_give_the_same_tables_and_do_not_outlive_a_snapshot(self):
        save_scraped_results(self.db, [result('1', 'Pilot A', 330), result('2', 'Pilot B', 300)])
        rally = {'rally_id': 224, 'surface': 'gravel', 'stages': [
            {'stage_number': n, 'stage_name': f'Etap {n}', 'stage_length_km': 10, 'results': [
                {'driver_name': 'Pilot A', 'car_number': '1', 'car_class': '2', 'time_str': f'06:0{n}:0'},
                {'driver_name': 'Pilot B', 'car_number': '2', 'car_class': '2', 'time_str': '05:30:0'}]}
            for n in range(1, 5)]}

        class Uncached(PredictionService):
            def predict_live_stage(self, **kwargs):
                return super().predict_live_stage(**{**kwargs, 'lookup_cache': None})

        service = PredictionService(self.db)
        with patch.object(service, '_calculate_baseline', wraps=service._calculate_baseline) as baseline:
            tables = calculate_rally_tables(rally, service)
            self.assertEqual(baseline.call_count, 2)  # Once per driver, not per cell.
        self.assertEqual(tables, calculate_rally_tables(rally, Uncached(self.db)))
        save_scraped_results(self.db, [result('1', 'Pilot A', 390)])
        self.assertNotEqual(calculate_rally_tables(rally, service)[4], tables[4])

    def test_driver_history_lookup_uses_an_index(self):
        plan = self.rows('EXPLAIN QUERY PLAN SELECT AVG(ratio_to_class_best) FROM stage_results '
                         'WHERE COALESCE(driver_id, driver_name) = ?', 'x')
        self.assertIn('idx_stage_results_driver_key', plan[0][3])


if __name__ == '__main__':
    unittest.main()
