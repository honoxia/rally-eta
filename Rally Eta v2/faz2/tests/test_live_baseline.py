"""Baz Tahmin: real class best x expected ratio, never an invented speed."""

import unittest
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile

from src.baseline.live_baseline import BaselineUnavailable, calculate_live_baseline, class_rows
from src.data.master_schema import apply_master_schema
from src.data.results_merge import save_scraped_results
from src.prediction.live_rally import calculate_rally_tables, estimate_field_for_driver
from src.prediction.prediction_service import PredictionService


def past(rally, stage, car, name, seconds, surface='gravel', status='OK'):
    return {'result_id': f'{rally}_ss{stage}_{car}', 'rally_id': str(rally), 'rally_name': 'Eski',
            'stage_number': stage, 'stage_name': f'SS{stage}', 'stage_length_km': 10.0, 'car_number': str(car),
            'driver_name': name, 'car_class': '2', 'time_str': str(seconds), 'time_seconds': float(seconds),
            'surface': surface, 'status': status}


def live(*stages):
    """stages: {driver: 'MM:SS:d'} per stage, all in class 2."""
    cars = {}
    return {'rally_id': 300, 'rally_name': 'Test Rallisi', 'surface': 'gravel', 'stages': [
        {'stage_number': number, 'stage_name': f'Etap {number}', 'stage_length_km': 10, 'results': [
            {'driver_name': name, 'car_number': str(cars.setdefault(name, len(cars) + 1)), 'car_class': '2',
             'time_str': value} for name, value in times.items()]}
        for number, times in enumerate(stages, 1)]}


class LiveBaselineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = str(Path(self.tmp.name) / 'test.db')
        apply_master_schema(self.db)

    def seconds(self, rally, driver, stage, **kwargs):
        return PredictionService(self.db).predict_live_stage(
            rally, driver, '2', stage, log_prediction=False, **kwargs)['predicted_time_seconds']

    def test_first_stage_uses_history_and_the_real_class_best(self):
        save_scraped_results(self.db, [past(200, 1, 1, 'A', 330), past(200, 1, 2, 'B', 300)])
        self.assertAlmostEqual(self.seconds(live({'B': '10:00:0'}), 'A', 1), 660.0)
        table = calculate_rally_tables(live({'B': '10:00:0'}, {}), PredictionService(self.db))
        self.assertNotIn('A', [row['Pilot'] for row in table[1]])  # Not entered in this rally.

    def test_class_leader_is_compared_with_the_best_rival(self):
        save_scraped_results(self.db, [past(200, 1, 1, 'A', 285), past(200, 1, 2, 'B', 300)])
        self.assertAlmostEqual(self.seconds(live({'B': '10:00:0'}), 'A', 1), 570.0)

    def test_current_rally_soon_outweighs_history(self):
        save_scraped_results(self.db, [past(200, 1, 1, 'A', 330), past(200, 1, 2, 'B', 300)])
        stage = {'A': '12:00:0', 'B': '10:00:0'}
        one = self.seconds(live(stage, {'B': '10:00:0'}), 'A', 2)
        three = self.seconds(live(stage, stage, stage, {'B': '10:00:0'}), 'A', 4)
        self.assertAlmostEqual(one, 600 * (1.1 ** .5 * 1.2) ** (1 / 1.5), places=3)
        self.assertTrue(660 < one < three < 720)

    def test_surface_effect_is_applied_to_history_once(self):
        rows = []
        for stage in range(1, 4):
            rows += [past(200, stage, 1, 'A', 330, 'asphalt'), past(200, stage, 2, 'B', 300, 'asphalt'),
                     past(201, stage, 1, 'A', 360, 'gravel'), past(201, stage, 2, 'B', 300, 'gravel')]
        save_scraped_results(self.db, rows)
        base = (1.2 * .4 + 1.1 * .3) / .7
        self.assertAlmostEqual(self.seconds(live({'B': '10:00:0'}), 'A', 1), 600 * base * 1.2 / 1.15, places=3)

    def test_no_number_without_a_finished_rival_or_any_knowledge_of_the_driver(self):
        save_scraped_results(self.db, [past(200, 1, 1, 'A', 330), past(200, 1, 2, 'B', 300)])
        for rally, driver in ((live({'A': '10:00:0'}), 'A'), (live({}), 'A'), (live({'B': '10:00:0'}), 'Yeni')):
            with self.subTest(driver=driver), self.assertRaises(BaselineUnavailable):
                self.seconds(rally, driver, 1)
        row = calculate_rally_tables(live({'A': '10:00:0'}), PredictionService(self.db))[1][0]
        self.assertEqual(row['Baz Tahmin'], '—')
        self.assertNotIn('Baz tahmin kullanılamadı', row['Açıklama'])

    def test_unknown_driver_uses_this_rally(self):
        rally = live({'Yeni': '11:00:0', 'B': '10:00:0'}, {'B': '10:00:0'})
        self.assertAlmostEqual(self.seconds(rally, 'Yeni', 2), 600 * (1.08 ** .25 * 1.1) ** (1 / 1.25), places=3)

    def test_super_rally_current_and_later_rallies_are_not_history(self):
        save_scraped_results(self.db, [
            past(200, 1, 1, 'A', 330), past(200, 1, 2, 'B', 300),
            past(200, 2, 1, 'A', 900, status='SUPER_RALLY'), past(200, 2, 2, 'B', 300),
            past(300, 1, 1, 'A', 600), past(300, 1, 2, 'B', 300),
            past(301, 1, 1, 'A', 600), past(301, 1, 2, 'B', 300)])
        self.assertAlmostEqual(self.seconds(live({'B': '10:00:0'}), 'A', 1), 660.0)
        with closing(sqlite3.connect(self.db)) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM stage_results WHERE status = 'SUPER_RALLY' "
                                          'AND ratio_to_class_best IS NULL').fetchone()[0], 1)

    def test_own_target_time_and_super_rally_rival_are_ignored(self):
        rally = live({'A': '11:00:0', 'B': '10:00:0'}, {'A': '05:00:0', 'B': '10:00:0', 'C': '01:00:0'})
        rally['stages'][1]['results'][2]['status'] = 'SUPER_RALLY'
        with_own = self.seconds(rally, 'A', 2)
        rally['stages'][1]['results'].pop(0)
        self.assertEqual(with_own, self.seconds(rally, 'A', 2))
        self.assertGreater(with_own, 600)

    def test_class_rows_only_contain_that_class(self):
        stage = live({'A': '10:00:0', 'B': '11:00:0'})['stages'][0]
        stage['results'][1]['car_class'] = '3'
        service = PredictionService(self.db)
        rows = class_rows(stage, 'Rally2', service._normalize_class, service._result_seconds)
        self.assertEqual(rows, [('A', 600.0)])
        with self.assertRaises(BaselineUnavailable):
            calculate_live_baseline({'stages': [stage]}, {'drivers': {}, 'class_ratio': {}}, driver_name='A',
                                    driver_id='a', normalized_class='Rally2', stage_number=1, surface='gravel',
                                    rows_of=lambda _stage: rows)

    def test_field_estimate_for_the_decision_screen_uses_earlier_stages_only(self):
        stage = {'A': '11:00:0', 'B': '10:00:0', 'C': '10:30:0'}
        rally = live(stage, stage, {'B': '05:00:0', 'C': '05:15:0'}, {'A': '30:00:0', 'B': '10:00:0', 'C': '10:30:0'})
        rally['stages'][1]['results'][0]['driver_name'] = 'A.'  # Same door number, other spelling.
        self.assertAlmostEqual(estimate_field_for_driver(rally, 'A.', 3).seconds, 330.0, places=1)
        self.assertEqual(estimate_field_for_driver(rally, 'A', 3).reference_count, 2)
        self.assertIsNone(estimate_field_for_driver(rally, 'A', 1))
        everything = estimate_field_for_driver(rally, 'A', 1, all_completed_stages=True)
        self.assertEqual(everything.reference_count, 2)  # SS2 and SS4; A has no SS3 time.


if __name__ == '__main__':
    unittest.main()
