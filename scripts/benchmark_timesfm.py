"""Isolated TimesFM trial; never changes the application or its database.

Prepare only (stdlib):
    .venv/bin/python scripts/benchmark_timesfm.py --prepare-only
Run in an environment with timesfm[mlx]:
    python scripts/benchmark_timesfm.py

Each step represents a rally stage, not an equally spaced clock measurement.
The target driver's time is hidden; other same-class target finishes are known.
This evaluates notional-time estimation, not forecasting before anyone finishes.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import json
import math
from pathlib import Path
import sqlite3
import statistics
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'Rally Eta v2/faz2'))
from src.prediction.manual_calculator import calculate_manual_stage_estimate


def build_cases(db: Path, min_context: int, max_context: int):
    connection = sqlite3.connect(db.resolve().as_uri() + '?mode=ro', uri=True)
    try:
        rows = connection.execute('''
            SELECT rally_id, stage_number, driver_name, trim(car_class),
                   stage_length_km, time_seconds, status
            FROM stage_results WHERE rally_id NOT LIKE 'test%'
              AND stage_number > 0 AND stage_length_km > 0 AND time_seconds > 0
            ORDER BY rally_id, stage_number, driver_name
        ''').fetchall()
    finally:
        connection.close()
    audit = Counter(input_rows=len(rows))
    grouped = defaultdict(set)
    for rally, stage, driver, klass, km, seconds, status in rows:
        if not klass or not driver or not all(math.isfinite(v) for v in (km, seconds)):
            audit['invalid_rows'] += 1
            continue
        if str(status).upper() not in ('OK', 'FINISHED'):
            audit['nonfinish_rows'] += 1
            continue
        grouped[rally, stage, driver].add((klass, km, seconds))
    stages = defaultdict(dict)
    for (rally, stage, driver), values in grouped.items():
        if len(values) != 1:
            audit['conflicting_driver_stage_groups'] += 1
            continue
        klass, km, seconds = next(iter(values))
        stages[rally, stage][driver] = (klass, km, seconds)
    rally_stages = defaultdict(list)
    for rally, stage in sorted(stages):
        rally_stages[rally].append(stage)
    cases = []
    for rally, numbers in sorted(rally_stages.items()):
        for index, target in enumerate(numbers):
            results = stages[rally, target]
            for driver, (klass, km, actual) in sorted(results.items()):
                rivals = [s for name, (k, _, s) in results.items()
                          if name != driver and k == klass]
                if not rivals:
                    continue
                references = []
                # Consecutive available stages; do not bridge missing results/classes.
                for previous in reversed(numbers[:index]):
                    record = stages[rally, previous].get(driver)
                    if record is None or record[0] != klass:
                        break
                    _, previous_km, own = record
                    best = min(s for k, _, s in stages[rally, previous].values() if k == klass)
                    references.append({'label': f'SS{previous}', 'km': previous_km,
                                       'best_time': str(best), 'driver_time': str(own)})
                    if len(references) == max_context:
                        break
                references.reverse()
                if len(references) < min_context:
                    continue
                best = min(rivals)
                baseline = calculate_manual_stage_estimate(
                    references, {'km': km, 'best_time': str(best)}, klass)
                # Keep original sequence positions for TimesFM. Manual calculator
                # applies its existing MAD filter; do not concatenate filtered steps.
                gap = [(float(r['driver_time']) - float(r['best_time'])) / r['km']
                       for r in references]
                pct = [(float(r['driver_time']) / float(r['best_time']) - 1) * 100
                       for r in references]
                cases.append({'rally': rally, 'stage': target, 'driver': driver,
                              'class': klass, 'actual': actual, 'target_km': km,
                              'target_best': best, 'context_stages': [r['label'] for r in references],
                              'gap_context': gap, 'pct_context': pct,
                              'manual_km': baseline.km_based_prediction_seconds,
                              'manual_pct': baseline.percentage_prediction_seconds,
                              'last_km': best + gap[-1] * km,
                              'last_pct': best * (1 + pct[-1] / 100)})
    audit['eligible_rallies'] = len({c['rally'] for c in cases})
    audit['eligible_cases'] = len(cases)
    audit['context_lengths'] = dict(sorted(Counter(len(c['gap_context']) for c in cases).items()))
    return cases, dict(audit)


def metrics(cases, method):
    errors = [abs(c[method] - c['actual']) for c in cases]
    percentages = [e / c['actual'] * 100 for e, c in zip(errors, cases)]
    rally_errors = defaultdict(list)
    for e, c in zip(percentages, cases):
        rally_errors[c['rally']].append(e)
    result = {'n': len(errors), 'mae_seconds': statistics.mean(errors),
              'median_absolute_seconds': statistics.median(errors),
              'mape_percent': statistics.mean(percentages),
              'macro_rally_mape_percent': statistics.mean(statistics.mean(v) for v in rally_errors.values()),
              'within_5_percent': sum(e <= 5 for e in percentages) / len(errors) * 100}
    if method.startswith('timesfm'):
        baseline = 'manual_km' if method.endswith('km') else 'manual_pct'
        result['wins_vs_corresponding_manual_percent'] = sum(
            abs(c[method] - c['actual']) < abs(c[baseline] - c['actual']) for c in cases
        ) / len(cases) * 100
    return result


def forecast(cases, batch_size):
    import numpy as np
    from timesfm3.mlx import TimesFM3Forecaster
    model = TimesFM3Forecaster.from_pretrained('google/timesfm-3.0-pytorch')
    for field, method in [('gap_context', 'timesfm_km'), ('pct_context', 'timesfm_pct')]:
        for start in range(0, len(cases), batch_size):
            chunk = cases[start:start + batch_size]
            predictions = list(model.predict_batch(
                [np.asarray(c[field], dtype=np.float32) for c in chunk],
                horizon=1, return_quantiles=False))
            if len(predictions) != len(chunk):
                raise RuntimeError('Model returned an unexpected number of forecasts')
            for case, prediction in zip(chunk, predictions):
                value = float(np.asarray(prediction.forecast).reshape(-1)[0])
                seconds = (case['target_best'] + value * case['target_km']
                           if method.endswith('km') else case['target_best'] * (1 + value / 100))
                if not math.isfinite(seconds) or seconds <= 0:
                    raise RuntimeError(f'Invalid prediction: {seconds}')
                case[method] = seconds
            print(f'{method}: {min(start + batch_size, len(cases))}/{len(cases)}', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', type=Path, default=ROOT / 'data/raw/rally_results.db')
    parser.add_argument('--out', type=Path, default=ROOT / 'outputs/timesfm_trial')
    parser.add_argument('--prepare-only', action='store_true')
    parser.add_argument('--min-context', type=int, default=4)
    parser.add_argument('--max-context', type=int, default=6)
    parser.add_argument('--batch-size', type=int, default=8)
    args = parser.parse_args()
    if not 1 <= args.min_context <= args.max_context or args.batch_size < 1:
        parser.error('Require 1 <= min-context <= max-context and batch-size >= 1')
    cases, audit = build_cases(args.db, args.min_context, args.max_context)
    if not cases:
        parser.error('No eligible test cases')
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / 'cases.json').write_text(json.dumps(cases, ensure_ascii=False, indent=2))
    report = {'status': 'prepared_only', 'model': 'google/timesfm-3.0-pytorch',
              'audit': audit, 'metrics': {}, 'protocol': {
                  'target_driver_result_hidden': True, 'future_reference_stages': False,
                  'target_other_class_members_results_known': True,
                  'manual_uses_existing_calculator': True,
                  'timesfm_uses_raw_ordered_context': True,
                  'min_context': args.min_context, 'max_context': args.max_context,
                  'limitations': ['Stage steps are not equally spaced in clock time.',
                                 'Short contexts; no minimum accuracy is guaranteed.',
                                 'Results include valid but potentially abnormal slow finishes.',
                                 'Target class best excludes the hidden driver; class leaders can be underestimated.',
                                 'Same rally and driver cases overlap; cases are not independent.']}}
    methods = ['manual_km', 'manual_pct', 'last_km', 'last_pct']
    if not args.prepare_only:
        try:
            forecast(cases, args.batch_size)
        except Exception as exc:
            report['status'] = 'model_failed'
            report['error'] = f'{type(exc).__name__}: {exc}'
        else:
            report['status'] = 'completed'
            methods += ['timesfm_km', 'timesfm_pct']
            (args.out / 'predictions.json').write_text(json.dumps(cases, ensure_ascii=False, indent=2))
    report['metrics'] = {method: metrics(cases, method) for method in methods}
    (args.out / 'summary.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if report['status'] == 'model_failed' else 0


if __name__ == '__main__':
    raise SystemExit(main())
