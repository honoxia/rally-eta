"""Blind backtest of the three notional-time methods.

Every finished (driver, stage) result is hidden in turn and re-estimated from
the rest of the rally, then compared with the real time.

    python scripts/validate_field_method.py --db <rally_results.db> --snapshots <dir> --out <records.json>

``--snapshots`` is a folder of JSON files written from
``TOSFEDSonucScraper.fetch_live_snapshot``. Records are written as JSON so the
calibration of the confidence band can be re-fitted without re-running.
"""
import argparse
import json
import sqlite3
import sys
from collections import Counter, defaultdict
from math import log
from pathlib import Path
from statistics import median

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.prediction.field_estimate import estimate_field_time  # noqa: E402
from src.prediction.live_rally import _course_key  # noqa: E402
from src.prediction.manual_calculator import parse_manual_time_input  # noqa: E402
from src.prediction.result_eligibility import is_reference_result  # noqa: E402


def load_db(path):
    rows = sqlite3.connect(path).execute(
        "select rally_id, stage_number, stage_name, stage_length_km, driver_name, trim(car_class), time_seconds "
        "from stage_results where rally_id not like 'test%' and stage_number>0 and time_seconds>0").fetchall()
    seen = defaultdict(set)
    for rally, stage, _, _, driver, _, seconds in rows:
        seen[rally, stage, driver].add(seconds)
    conflicted = {(rally, stage) for (rally, stage, _), values in seen.items() if len(values) > 1}
    rallies = {}
    for rally, stage, name, km, driver, klass, seconds in rows:
        if (rally, stage) in conflicted:
            continue
        data = rallies.setdefault(f"db-{rally}", {"stages": {}, "classes": defaultdict(Counter)})
        info = data["stages"].setdefault(stage, {"stage_name": name, "stage_length_km": km or 0, "times": {}})
        info["times"][driver] = seconds
        data["classes"][driver][klass] += 1
    for data in rallies.values():
        data["classes"] = {driver: counts.most_common(1)[0][0] for driver, counts in data["classes"].items()}
    return rallies


def load_snapshots(folder):
    rallies = {}
    for path in sorted(Path(folder).glob("snap_*.json")):
        snap = json.loads(path.read_text())
        data = {"stages": {}, "classes": {}}
        for stage in snap["stages"]:
            times = {}
            for result in stage.get("results", []):
                car = str(result.get("car_number") or "").lstrip("#")
                if not car:
                    continue
                data["classes"][car] = result.get("car_class") or data["classes"].get(car, "")
                if is_reference_result(result):
                    try:
                        times[car] = parse_manual_time_input(result.get("time_str", ""))
                    except ValueError:
                        pass
            if times:
                data["stages"][int(stage["stage_number"])] = {
                    "stage_name": stage.get("stage_name"), "stage_length_km": stage.get("stage_length_km") or 0,
                    "times": times}
        rallies[f"2026-{snap.get('rally_id')}"] = data
    return rallies


def current_methods(stages, classes, driver, target, references, limit):
    """The program's km-based and percentage methods (class best, mean, MAD drop)."""
    klass = classes.get(driver)
    others = [t for name, t in stages[target]["times"].items() if name != driver and classes.get(name) == klass]
    target_km = stages[target]["stage_length_km"]
    if not others or not target_km:
        return None, None
    usable = [s for s in references if driver in stages[s]["times"] and stages[s]["stage_length_km"]]
    usable = usable[-limit:] if limit else usable
    if not usable:
        return None, None
    rows = []
    for s in usable:
        best = min(t for name, t in stages[s]["times"].items() if classes.get(name) == klass)
        own = stages[s]["times"][driver]
        rows.append((own / best, (own - best) / stages[s]["stage_length_km"]))
    if len(rows) >= 4:
        mid = median(r for r, _ in rows)
        mad = median(abs(r - mid) for r, _ in rows) * 1.4826
        threshold = max(3 * mad, 0.10 * mid)
        flagged = sorted((row for row in rows if abs(row[0] - mid) > threshold),
                         key=lambda row: -abs(row[0] - mid))[: len(rows) - 3]
        rows = [row for row in rows if row not in flagged]
    best = min(others)
    ratio = sum(r for r, _ in rows) / len(rows)
    per_km = sum(d for _, d in rows) / len(rows)
    return best + per_km * target_km, best * ratio


def run(rallies, mode):
    records = []
    for rally_id, data in rallies.items():
        stages, classes = data["stages"], data["classes"]
        numbers = sorted(stages)
        if len(numbers) < 3:
            continue
        keys = {n: _course_key(stages[n]) for n in numbers}
        times = {n: stages[n]["times"] for n in numbers}
        level = {n: median(log(t) for t in times[n].values()) for n in numbers}
        norm = {}
        for n in numbers:
            for name, t in times[n].items():
                norm.setdefault(name, {})[n] = log(t) - level[n]
        for target in numbers:
            references = [n for n in numbers if (n < target if mode == "prev" else n != target)]
            for driver, actual in times[target].items():
                if not any(driver in times[n] for n in references):
                    continue
                own_norm = median(norm[driver].values())
                est = estimate_field_time(times, classes, driver, target, references, keys)
                km, pct = current_methods(stages, classes, driver, target, references, 6 if mode == "prev" else 0)
                klass = classes.get(driver)
                records.append({
                    "rally": rally_id, "mode": mode, "stage": target, "driver": driver, "actual": actual,
                    "target_dev": abs(norm[driver][target] - own_norm),
                    "class_rivals": sum(1 for name in times[target] if name != driver and classes.get(name) == klass),
                    "km": km, "pct": pct,
                    **({} if est is None else {
                        "field": est.seconds, "pair": est.pair_seconds, "transfer": est.transfer_seconds,
                        "model": est.model_seconds, "n_ref": est.reference_count, "own_spread": est.own_spread,
                        "disagreement": est.disagreement}),
                })
    return records


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--db")
    parser.add_argument("--snapshots")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    rallies = {}
    if args.db:
        rallies.update(load_db(args.db))
    if args.snapshots:
        rallies.update(load_snapshots(args.snapshots))
    records = run(rallies, "prev") + run(rallies, "all")
    Path(args.out).write_text(json.dumps(records))
    print(len(records), "records from", len(rallies), "rallies")
