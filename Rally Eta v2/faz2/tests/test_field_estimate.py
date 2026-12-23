import unittest

from src.prediction.field_estimate import estimate_field_time, weighted_quantile
from src.prediction.live_rally import calculate_rally_tables
from src.prediction.manual_calculator import format_manual_time

# Stage base times and each driver's pace relative to the field.
BASE = {1: 600.0, 2: 500.0, 3: 620.0, 4: 480.0}
PACE = {'A': 1.00, 'B': 1.03, 'C': 1.06, 'D': 1.10, 'E': 1.15, 'Solo': 1.08}
CLASSES = {'A': '2', 'B': '2', 'C': '3', 'D': '3', 'E': 'K3', 'Solo': 'K4'}


def field(hidden=('Solo', 4)):
    return {stage: {name: base * pace for name, pace in PACE.items() if (name, stage) != hidden}
            for stage, base in BASE.items()}


class FieldEstimateTests(unittest.TestCase):
    def test_single_car_class_gets_the_time_its_pace_implies(self):
        estimate = estimate_field_time(field(), CLASSES, 'Solo', 4, [1, 2, 3])
        self.assertAlmostEqual(estimate.seconds, 480.0 * 1.08, places=3)
        self.assertEqual((estimate.reference_count, estimate.rival_count), (3, 5))
        self.assertLess(estimate.low_seconds, estimate.seconds)
        self.assertGreater(estimate.high_seconds, estimate.seconds)

    def test_one_rivals_incident_on_the_target_does_not_move_the_estimate(self):
        times = field()
        times[4]['B'] += 120
        estimate = estimate_field_time(times, CLASSES, 'Solo', 4, [1, 2, 3])
        self.assertAlmostEqual(estimate.seconds, 480.0 * 1.08, delta=0.5)

    def test_drivers_own_bad_reference_stage_is_outvoted(self):
        times = field()
        times[2]['Solo'] += 90
        estimate = estimate_field_time(times, CLASSES, 'Solo', 4, [1, 2, 3])
        self.assertAlmostEqual(estimate.seconds, 480.0 * 1.08, delta=0.5)

    def test_erratic_driver_gets_a_wider_band_and_a_lower_grade(self):
        clean = estimate_field_time(field(), CLASSES, 'Solo', 4, [1, 2, 3])
        times = field()
        times[2]['Solo'] += 90
        times[3]['Solo'] += 40
        erratic = estimate_field_time(times, CLASSES, 'Solo', 4, [1, 2, 3])
        self.assertGreater(erratic.half_width_pct, 2 * clean.half_width_pct)
        self.assertGreater(erratic.grade, clean.grade)

    def test_single_reference_stage_doubles_the_band(self):
        one = estimate_field_time(field(), CLASSES, 'Solo', 4, [1])
        three = estimate_field_time(field(), CLASSES, 'Solo', 4, [1, 2, 3])
        self.assertGreater(one.half_width_pct, 1.8 * three.half_width_pct)

    def test_own_target_time_is_never_used(self):
        times = field(hidden=None)
        times[4]['Solo'] = 999.0
        estimate = estimate_field_time(times, CLASSES, 'Solo', 4, [1, 2, 3, 4])
        self.assertAlmostEqual(estimate.seconds, 480.0 * 1.08, places=3)

    def test_no_reference_or_no_linking_rival_gives_no_estimate(self):
        self.assertIsNone(estimate_field_time(field(), CLASSES, 'Solo', 4, []))
        self.assertIsNone(estimate_field_time({1: {'Solo': 600.0}, 4: {'A': 480.0}}, CLASSES, 'Solo', 4, [1]))

    def test_weighted_quantile_interpolates_and_respects_weights(self):
        self.assertEqual(weighted_quantile([1.0, 3.0], [1, 1]), 2.0)
        self.assertEqual(weighted_quantile([5.0], [1]), 5.0)
        self.assertLess(weighted_quantile([1.0, 2.0, 10.0], [5, 5, 1]), 2.0)


class LiveTableFieldColumnTests(unittest.TestCase):
    def rally(self):
        times = field()
        return {
            'rally_id': 1, 'rally_name': 'Test', 'surface': 'gravel',
            'entrants': [{'driver_name': name, 'car_number': str(i), 'car_class': CLASSES[name]}
                         for i, name in enumerate(PACE, 1)],
            'stages': [{'stage_number': stage, 'stage_name': f'Etap {stage}', 'stage_length_km': 10,
                        'results': [{'driver_name': name, 'car_number': str(list(PACE).index(name) + 1),
                                     'car_class': CLASSES[name], 'time_str': format_manual_time(seconds)}
                                    for name, seconds in times[stage].items()]} for stage in BASE],
        }

    def test_single_car_class_row_has_only_the_field_estimate(self):
        row = next(r for r in calculate_rally_tables(self.rally())[4] if r['Pilot'] == 'Solo')
        self.assertEqual((row['Km Bazlı'], row['Yüzde Bazlı']), ('—', '—'))
        self.assertEqual(row['Saha Bazlı'], format_manual_time(480.0 * 1.08))
        self.assertEqual(row['Durum'], 'Yalnız saha tahmini')
        self.assertIn(' – ', row['Saha Aralığı (%90)'])

    def test_field_estimate_uses_only_earlier_stages_by_default(self):
        rally = self.rally()
        for result in rally['stages'][3]['results']:
            result['time_str'] = '20:00:000'  # a later stage must not leak into SS3
        row = next(r for r in calculate_rally_tables(rally)[3] if r['Pilot'] == 'Solo')
        self.assertIn('2 etap', row['Saha Güveni'])

    def test_notional_time_is_not_a_field_reference(self):
        rally = self.rally()
        for result in rally['stages'][1]['results']:
            if result['driver_name'] == 'B':
                result['time_str'] = '20:00:000'
        marked = calculate_rally_tables(rally, notional_cars={2: ['2']}, all_completed_stages=True)[4]
        row = next(r for r in marked if r['Pilot'] == 'Solo')
        self.assertEqual(row['Saha Bazlı'], format_manual_time(480.0 * 1.08))


if __name__ == '__main__':
    unittest.main()
