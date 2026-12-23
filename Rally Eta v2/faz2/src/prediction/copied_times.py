"""Recognize stage times that were copied from an earlier pass of the same course.

When a stage is stopped, stewards sometimes give the remaining cars the time of
their first pass. TOSFED publishes it like a normal finish, but nobody drove it,
so it must not be a reference for anyone.
"""

import re

from src.prediction.manual_calculator import parse_manual_time_input
from src.prediction.result_eligibility import is_reference_result

COPIED_STATUS = 'COPIED_TIME'
# In 4,563 pairs of passes a lone driver matched to the tenth 12 times, and two
# drivers in one pair can still be chance. Three or more have only been copies.
MIN_IDENTICAL = 3


def course_key(stage):
    """Identify passes of one course: same name without ÖE/pass numbers, same km."""
    name = str(stage.get('stage_name') or '').casefold()
    name = re.sub(r'^\s*öe\s*\d+', '', name)
    name = re.sub(r'\d+(?:[.,]\d+)?\s*km', '', name)
    name = re.sub(r'\bsss?\b|\d+', ' ', name)
    name = ' '.join(re.sub(r'[^\w]+', ' ', name).split())
    try:
        km = round(float(stage.get('stage_length_km') or 0), 2)
    except (TypeError, ValueError):
        km = 0
    return (name, km) if name and km > 0 else None


def is_copied_time(result):
    return str(result.get('status') or '').strip().upper() == COPIED_STATUS


def _times_by_car(stage):
    times = {}
    for result in stage.get('results') or []:
        car = re.match(r'#?(\d+)', str(result.get('car_number') or '').strip())
        if not car or not is_reference_result(result):
            continue
        try:
            times[car[1]] = (parse_manual_time_input(result.get('time_str', '')), result)
        except ValueError:
            continue
    return times


def mark_copied_times(stages):
    """Set COPIED_STATUS on copied results in place; return how many were marked."""
    ordered = sorted(stages, key=lambda stage: int(stage.get('stage_number') or 0))
    times = [_times_by_car(stage) for stage in ordered]  # Read before anything is marked.
    marked = 0
    for index, stage in enumerate(ordered):
        key = course_key(stage)
        if not key:
            continue
        for earlier in range(index):
            if course_key(ordered[earlier]) != key:
                continue
            same = [result for car, (seconds, result) in times[index].items()
                    if car in times[earlier] and abs(times[earlier][car][0] - seconds) < 0.001]
            if len(same) >= MIN_IDENTICAL:
                for result in same:
                    marked += not is_copied_time(result)
                    result['status'] = COPIED_STATUS
    return marked
