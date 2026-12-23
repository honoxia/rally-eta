"""Third notional-time method: whole-field estimate with a confidence band.

The km-based and percentage methods hang on one number, the class best. This
method uses every finisher of the target stage instead, so it still works when
the class has a single car, and no single rival's bad stage can move it.

Three independent calculations are made and the middle one is taken:

1. Rival pairing  - each rival's target time, shifted by the driver's median
   gap to that rival on the reference stages.
2. Stage transfer - each of the driver's own reference stages converted to the
   target stage with the field's median target/reference ratio.
3. Field model    - robust "stage difficulty + driver pace" fit.

The band is fitted on 2023-2025 results (live mode: earlier stages only) and
checked blind on the seven 2026 rallies, where the real time of an
incident-free run fell inside it 89.7% of the time. Reproduce with
scripts/validate_field_method.py.
"""

from __future__ import annotations

from dataclasses import dataclass
from math import exp, log, sqrt
from statistics import median
from typing import Hashable, Mapping, Sequence

# Rival weighting. Results are insensitive to these (x4 changes move the median
# error by <0.05 points), so they are fixed rather than tuned per rally.
PACE_KERNEL = 0.08        # rivals within ~8% of the driver's pace dominate
SPREAD_FLOOR = 0.01
SAME_CLASS_WEIGHT = 2.0
SAME_COURSE_WEIGHT = 3.0  # another pass of the target course counts triple
HUBER_C = 0.02

# Confidence band (log scale), fitted on the records written by
# scripts/validate_field_method.py. A driver's own spread over few stages is
# noisy, so it is shrunk toward the pooled value; one reference stage says
# nothing about consistency, so that band is doubled.
POOLED_STAGE_SD = 0.0167  # typical stage-to-stage spread of a driver
SHRINK_STAGES = 6.0
SIGMA_FLOOR = 0.01
DISAGREEMENT_WEIGHT = 0.0
SINGLE_REFERENCE_FACTOR = 2.0
Z_90 = 1.70
GRADE_LIMITS = ((3.0, "A"), (5.0, "B"), (8.0, "C"))  # 90% half-width in percent


@dataclass(frozen=True)
class FieldRival:
    """One rival's part in the rival-pairing calculation."""
    name: Hashable
    car_class: str
    target_seconds: float
    gap_ratio: float        # driver time / rival time over their shared references
    stage_count: int
    implied_seconds: float
    weight: float           # share of the total, 0-1


@dataclass(frozen=True)
class FieldTransfer:
    """One of the driver's own times in the stage-transfer calculation."""
    stage: int
    own_seconds: float
    factor: float           # target time / this stage's time for the field
    converted_seconds: float
    rival_count: int
    weight: float           # share of the total, 0-1


@dataclass(frozen=True)
class FieldEstimate:
    seconds: float
    low_seconds: float
    high_seconds: float
    half_width_pct: float
    grade: str
    pair_seconds: float
    transfer_seconds: float
    model_seconds: float
    reference_count: int
    rival_count: int
    own_spread: float | None  # driver's stage-to-stage spread (log), None with <2 references
    disagreement: float       # max-min of the three calculations (log)
    sigma: float
    rivals: tuple[FieldRival, ...] = ()        # heaviest first
    transfers: tuple[FieldTransfer, ...] = ()  # in stage order


def weighted_quantile(values: Sequence[float], weights: Sequence[float], q: float = 0.5) -> float:
    """Interpolated weighted quantile; with two equal weights the median is their mean."""
    if len(values) == 1:
        return float(values[0])
    pairs = sorted(zip(values, weights))
    total = sum(weight for _, weight in pairs)
    cumulative, points = 0.0, []
    for value, weight in pairs:
        points.append(((cumulative + 0.5 * weight) / total, value))
        cumulative += weight
    if q <= points[0][0]:
        return float(points[0][1])
    for (q0, v0), (q1, v1) in zip(points, points[1:]):
        if q <= q1:
            return float(v0 + (v1 - v0) * (q - q0) / (q1 - q0)) if q1 > q0 else float(v1)
    return float(points[-1][1])


def band_sigma(own_spread: float | None, reference_count: int, disagreement: float) -> float:
    """Log-scale standard error of the estimate for a normal (incident-free) run."""
    stages = min(int(reference_count), 8)
    own = own_spread or 0.0
    variance = ((stages - 1) * own ** 2 + SHRINK_STAGES * POOLED_STAGE_SD ** 2) / ((stages - 1) + SHRINK_STAGES)
    sigma = sqrt(SIGMA_FLOOR ** 2 + variance * (1 + 1 / stages) + DISAGREEMENT_WEIGHT * disagreement ** 2)
    return sigma * (SINGLE_REFERENCE_FACTOR if stages == 1 else 1.0)


def grade_for(half_width_pct: float) -> str:
    return next((grade for limit, grade in GRADE_LIMITS if half_width_pct <= limit), "D")


def estimate_field_time(
    times: Mapping[int, Mapping[Hashable, float]],
    classes: Mapping[Hashable, str],
    driver: Hashable,
    target: int,
    references: Sequence[int],
    course_keys: Mapping[int, Hashable] | None = None,
) -> FieldEstimate | None:
    """Estimate ``driver``'s time on stage ``target``.

    ``times[stage][name]`` holds seconds of results that may be used as
    references (normal finishes only). The driver's own target time, if
    present, is ignored. Returns None when the driver has no reference stage
    or no rival links the reference stages to the target.
    """
    logs = {stage: {name: log(value) for name, value in rows.items() if value and value > 0}
            for stage, rows in times.items()}
    target_logs = {name: value for name, value in logs.get(target, {}).items() if name != driver}
    own = {stage: logs[stage][driver] for stage in references
           if stage != target and driver in logs.get(stage, {})}
    if not own or not target_logs:
        return None
    driver_class = classes.get(driver)

    # Driver's gap to each rival over the stages both finished.
    gaps: dict[Hashable, tuple[float, float, int]] = {}
    for rival in {name for stage in own for name in logs[stage]} - {driver}:
        diffs = [own[stage] - logs[stage][rival] for stage in own if rival in logs[stage]]
        if diffs:
            gap = median(diffs)
            gaps[rival] = (gap, median(abs(diff - gap) for diff in diffs), len(diffs))

    def pace_weight(rival: Hashable) -> float:
        weight = exp(-abs(gaps[rival][0]) / PACE_KERNEL)
        return weight * (SAME_CLASS_WEIGHT if classes.get(rival) == driver_class else 1.0)

    rivals = [rival for rival in target_logs if rival in gaps]
    if not rivals:
        return None

    # 1. Rival pairing.
    pair_logs = [target_logs[rival] + gaps[rival][0] for rival in rivals]
    pair_weights = [gaps[rival][2] / (gaps[rival][2] + 1.0) * pace_weight(rival) / (SPREAD_FLOOR + gaps[rival][1])
                    for rival in rivals]
    pair = weighted_quantile(pair_logs, pair_weights)

    # 2. Stage transfer.
    target_key = (course_keys or {}).get(target)
    converted, stage_weights, links = [], [], []
    for stage, own_log in own.items():
        linked = [rival for rival in rivals if rival in logs[stage]]
        if not linked:
            continue
        factor = weighted_quantile([target_logs[rival] - logs[stage][rival] for rival in linked],
                                   [pace_weight(rival) for rival in linked])
        converted.append(own_log + factor)
        links.append((stage, own_log, factor, len(linked)))
        same_course = target_key is not None and (course_keys or {}).get(stage) == target_key
        stage_weights.append(SAME_COURSE_WEIGHT if same_course else 1.0)
    if not converted:
        return None
    transfer = weighted_quantile(converted, stage_weights)
    if len(converted) >= 3:
        middle = median(converted)
        own_spread = 1.4826 * median(abs(value - middle) for value in converted)
    elif len(converted) == 2:
        own_spread = abs(converted[0] - converted[1]) / 1.128
    else:
        own_spread = None

    # 3. Field model.
    model = _robust_additive(logs, driver, target, list(own))

    middle = median([pair, transfer, model])
    disagreement = max(pair, transfer, model) - min(pair, transfer, model)
    sigma = band_sigma(own_spread, len(converted), disagreement)
    half = Z_90 * sigma
    half_pct = (exp(half) - 1) * 100
    pair_total, stage_total = sum(pair_weights), sum(stage_weights)
    rival_details = sorted(
        (FieldRival(rival, classes.get(rival) or '', exp(target_logs[rival]), exp(gaps[rival][0]), gaps[rival][2],
                    exp(value), weight / pair_total)
         for rival, value, weight in zip(rivals, pair_logs, pair_weights)),
        key=lambda item: (-item.weight, str(item.name)))
    transfer_details = [
        FieldTransfer(stage, exp(own_log), exp(factor), exp(own_log + factor), linked, weight / stage_total)
        for (stage, own_log, factor, linked), weight in zip(links, stage_weights)]
    return FieldEstimate(
        seconds=exp(middle), low_seconds=exp(middle - half), high_seconds=exp(middle + half),
        half_width_pct=half_pct, grade=grade_for(half_pct),
        pair_seconds=exp(pair), transfer_seconds=exp(transfer), model_seconds=exp(model),
        reference_count=len(converted), rival_count=len(rivals),
        own_spread=own_spread, disagreement=disagreement, sigma=sigma,
        rivals=tuple(rival_details), transfers=tuple(sorted(transfer_details, key=lambda item: item.stage)),
    )


def _robust_additive(logs, driver, target, references) -> float:
    """log t = stage + driver, fitted with Huber weights; returns the driver's target value."""
    stages = references + [target]
    cells = {(name, stage): value for stage in stages for name, value in logs.get(stage, {}).items()
             if not (name == driver and stage == target)}
    names = {name for name, _ in cells}
    by_stage = {stage: [name for name in names if (name, stage) in cells] for stage in stages}
    by_name = {name: [stage for stage in stages if (name, stage) in cells] for name in names}
    level = {stage: median(cells[name, stage] for name in by_stage[stage]) for stage in stages}
    pace = {name: median(cells[name, stage] - level[stage] for stage in by_name[name]) for name in names}

    def weight(residual: float) -> float:
        return min(1.0, HUBER_C / max(abs(residual), 1e-9))

    for _ in range(12):
        for stage in stages:
            residuals = [cells[name, stage] - level[stage] - pace[name] for name in by_stage[stage]]
            weights = [weight(residual) for residual in residuals]
            level[stage] += sum(w * r for w, r in zip(weights, residuals)) / sum(weights)
        for name in names:
            residuals = [cells[name, stage] - level[stage] - pace[name] for stage in by_name[name]]
            weights = [weight(residual) for residual in residuals]
            pace[name] += sum(w * r for w, r in zip(weights, residuals)) / sum(weights)
    return level[target] + pace[driver]
