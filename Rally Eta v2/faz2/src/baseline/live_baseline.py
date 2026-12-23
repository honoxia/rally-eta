"""Baseline ("Baz Tahmin") for a live stage: class best x the driver's usual gap.

time = fastest same-class rival on the target stage x expected ratio

The expected ratio blends two things the driver has really done, both measured
against the fastest *other* car of the class, so a class leader can be faster
than 1.0:

* history  - weighted median ratio of the last five earlier rallies, adjusted to
             the surface once;
* this rally - median ratio of the stages finished before the target.

One stage of this rally weighs twice as much as the whole history
(HISTORY_WEIGHT = 0.5). That weight was chosen on the 2024-2025 rallies and
checked blind on the seven 2026 rallies: median error 13.3 s, against 65.8 s
for the former fixed-speed formula.
"""

from __future__ import annotations

from collections import defaultdict
from math import exp, log
from statistics import mean, median
from typing import Any, Dict, List, Mapping, Optional, Sequence

from src.prediction.result_eligibility import is_reference_result

RALLY_WEIGHTS = (0.40, 0.30, 0.20, 0.10, 0.10)  # newest first
HISTORY_WEIGHT = 0.5  # history counts as this many stages of the current rally
MIN_SURFACE_STAGES = 3
MIN_CLASS_RESULTS = 30
DEFAULT_CLASS_RATIO = 1.08


class BaselineUnavailable(ValueError):
    """There is not enough real data for a baseline; no number may be shown."""


def _ratios_to_best_rival(rows: Sequence[tuple]) -> List[tuple]:
    """[(driver, seconds)] of one class on one stage -> [(driver, ratio)]."""
    if len(rows) < 2:
        return []
    ordered = sorted(rows, key=lambda item: item[1])
    fastest, second = ordered[0][1], ordered[1][1]
    return [(driver, seconds / (second if index == 0 else fastest))
            for index, (driver, seconds) in enumerate(ordered)]


def load_history(conn) -> Dict[str, Any]:
    """Read every driver's ratios from normal finishes in stage_results.

    Assigned super-rally times and retirements are stored with another status
    and are never part of a driver's form.
    """
    groups = defaultdict(list)
    query = """
        SELECT rally_id, stage_number, COALESCE(normalized_class, car_class), LOWER(surface),
               COALESCE(driver_id, driver_name), time_seconds
        FROM stage_results
        WHERE time_seconds > 0 AND UPPER(COALESCE(status, 'FINISHED')) IN ('FINISHED', 'OK')
    """
    for rally_id, stage, car_class, surface, driver, seconds in conn.execute(query):
        groups[str(rally_id), stage, car_class, surface].append((driver, float(seconds)))

    drivers: Dict[str, List[tuple]] = defaultdict(list)
    classes: Dict[str, List[float]] = defaultdict(list)
    for (rally_id, _stage, car_class, surface), rows in groups.items():
        for driver, ratio in _ratios_to_best_rival(rows):
            drivers[driver].append((rally_id, surface, ratio))
            classes[car_class].append(ratio)
    names = dict(conn.execute("SELECT CAST(rally_id AS TEXT), MAX(rally_name) FROM stage_results GROUP BY rally_id"))
    return {
        "drivers": dict(drivers),
        "rally_names": names,
        "class_ratio": {name: median(values) for name, values in classes.items()
                        if len(values) >= MIN_CLASS_RESULTS},
    }


def _rally_order(rally_id: str) -> int:
    return int(rally_id) if str(rally_id).isdigit() else -1


def driver_history(history: Mapping[str, Any], driver_id: str, rally_id: str, surface: str) -> Optional[Dict[str, Any]]:
    """Summarize the driver's earlier rallies; the current one is never included."""
    current = _rally_order(rally_id)
    by_rally: Dict[str, List[tuple]] = defaultdict(list)
    for past_rally, past_surface, ratio in history["drivers"].get(driver_id, []):
        if past_rally != str(rally_id) and (current < 0 or _rally_order(past_rally) < current):
            by_rally[past_rally].append((past_surface, ratio))
    if not by_rally:
        return None

    recent = sorted(by_rally, key=_rally_order, reverse=True)[:len(RALLY_WEIGHTS)]
    weights = RALLY_WEIGHTS[:len(recent)]
    form = [median(ratio for _, ratio in by_rally[name]) for name in recent]
    everything = [item for rows in by_rally.values() for item in rows]
    same_surface = [ratio for past_surface, ratio in everything if past_surface == str(surface).lower()]
    surface_adj = 1.0
    if len(same_surface) >= MIN_SURFACE_STAGES:
        surface_adj = mean(same_surface) / mean(ratio for _, ratio in everything)
    return {
        "ratio": sum(value * weight for value, weight in zip(form, weights)) / sum(weights),
        "surface_adj": surface_adj,
        "data_points": len(recent),
        "total_stages": sum(len(by_rally[name]) for name in recent),
        "rallies": [
            {"rally_id": name, "name": (history.get("rally_names") or {}).get(name) or "",
             "stage_count": len(by_rally[name]), "ratio": value, "weight": weight / sum(weights)}
            for name, value, weight in zip(recent, form, weights)
        ],
    }


def class_rows(stage: Mapping[str, Any], normalized_class: str, normalize, seconds_of) -> List[tuple]:
    """[(driver, seconds)] of the normal finishes of one class on a live stage."""
    rows = []
    for result in stage.get("results") or []:
        name = str(result.get("driver_name") or "").strip()
        if not name or not is_reference_result(result):
            continue
        seconds = seconds_of(result)
        if seconds and seconds > 0 and normalize(result.get("car_class")) == normalized_class:
            rows.append((name, float(seconds)))
    return rows


def calculate_live_baseline(
    rally_data: Mapping[str, Any],
    history: Mapping[str, Any],
    *,
    driver_name: str,
    driver_id: str,
    normalized_class: str,
    stage_number: int,
    surface: str,
    rows_of,
) -> Dict[str, Any]:
    """Return the expected time and its parts; raise BaselineUnavailable if unknown.

    ``rows_of(stage)`` gives that stage's class_rows() for the driver's class.
    """
    driver_name = driver_name.strip()
    stages = rally_data.get("stages") or []
    number_of = lambda stage: int(stage.get("stage_number") or 0)

    rivals = [
        (seconds, name)
        for stage in stages if number_of(stage) == int(stage_number)
        for name, seconds in rows_of(stage)
        if name != driver_name
    ]
    if not rivals:
        raise BaselineUnavailable(
            f"SS{stage_number} etabını aynı sınıftan bitiren rakip henüz yok; veri bekleniyor."
        )

    used_stages = []
    for stage in stages:
        if not 0 < number_of(stage) < int(stage_number):
            continue
        rows = rows_of(stage)
        for name, ratio in _ratios_to_best_rival(rows):
            if name == driver_name:
                own = next(seconds for driver, seconds in rows if driver == name)
                rival, rival_seconds = min((row for row in rows if row[0] != name), key=lambda row: row[1])
                used_stages.append({"stage": number_of(stage), "own_seconds": own, "rival": rival,
                                    "rival_seconds": rival_seconds, "ratio": ratio})
    current = [item["ratio"] for item in used_stages]
    past = driver_history(history, driver_id, str(rally_data.get("rally_id") or ""), surface)
    if past is None and not current:
        raise BaselineUnavailable("Pilotun geçmiş yarışı veya bu yarışta önceki derecesi yok.")

    if past:
        base_ratio, surface_adj, weight = past["ratio"], past["surface_adj"], HISTORY_WEIGHT
    else:
        # The class's typical gap says less about this driver than own history.
        base_ratio = history["class_ratio"].get(normalized_class, DEFAULT_CLASS_RATIO)
        surface_adj, weight = 1.0, HISTORY_WEIGHT / 2
    expected = log(base_ratio * surface_adj)
    if current:
        expected = (weight * expected + len(current) * log(median(current))) / (weight + len(current))

    ratio = exp(expected)
    best, best_driver = min(rivals)
    return {
        "class_best_seconds": best,
        "ratio": ratio,
        "seconds": best * ratio,
        "baseline_ratio": base_ratio,
        "surface_adj": surface_adj,
        "rally_factor": ratio / (base_ratio * surface_adj),
        "stages_analyzed": len(current),
        "data_points": past["data_points"] if past else 0,
        "total_stages": past["total_stages"] if past else 0,
        "details": {
            "best_seconds": best,
            "best_driver": best_driver,
            "baseline_ratio": base_ratio,
            "surface_adj": surface_adj,
            "current": sorted(used_stages, key=lambda item: item["stage"]),
            "current_ratio": median(current) if current else None,
            "current_weight": len(current) / (weight + len(current)),
            "history": past["rallies"] if past else [],
        },
    }
