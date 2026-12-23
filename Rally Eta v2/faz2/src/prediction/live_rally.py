"""Recalculate every stage and entrant from one consistent rally snapshot."""

from copy import deepcopy
import re
from statistics import mean, median
from src.baseline.live_baseline import BaselineUnavailable
from src.prediction.copied_times import course_key as _course_key, is_copied_time
from src.prediction.result_eligibility import is_reference_result, is_super_rally

from src.prediction.field_estimate import estimate_field_time
from src.prediction.manual_calculator import (
    build_manual_payload_from_rally,
    calculate_manual_stage_estimate,
    format_manual_time,
    parse_manual_time_input,
)


FIELD_GRADE_LABELS = {'A': 'A · yüksek', 'B': 'B · iyi', 'C': 'C · orta', 'D': 'D · düşük'}


def finished_seconds(result):
    if not is_reference_result(result):
        return None
    try:
        return parse_manual_time_input(result.get('time_str', ''))
    except ValueError:
        return None


def _car_number_key(value):
    text = str(value or '').strip()
    match = re.fullmatch(r'#?(\d+)\s*(?:SR|R)?', text, re.IGNORECASE)
    return (0, int(match[1]), '') if match else (1, 0, text.casefold())


def sort_stage_rows(rows, stage, *, by='start_list'):
    """Respect published start-list order; use numeric door numbers otherwise."""
    entries = stage.get('entrants') or []
    ranks = {_car_number_key(entry.get('car_number')): index
             for index, entry in enumerate(entries)
             if _car_number_key(entry.get('car_number'))[0] == 0}
    names = {entry.get('driver_name'): index for index, entry in enumerate(entries)}

    def key(row):
        number = _car_number_key(row.get('No'))
        rank = ranks.get(number, names.get(row.get('Pilot'), len(entries)))
        return (rank if by == 'start_list' else 0, number, str(row.get('Pilot') or ''))

    return sorted(rows, key=key)


def _driver_seconds(stage):
    return {r['driver_name']: (r.get('car_class'), finished_seconds(r))
            for r in stage.get('results', []) if r.get('driver_name')}


def same_course_estimate(stages, target, driver_name, car_class, *, later_allowed=True):
    """Driver's time on another pass of the course × the class's median pass ratio.

    The ratio is target time / other-pass time over same-class drivers with a
    normal finish in both passes. Returns (seconds, note, passes) or None.
    """
    key = _course_key(target)
    if not key:
        return None
    target_number = int(target['stage_number'])
    target_times = _driver_seconds(target)
    estimates, notes, passes = [], [], []
    for stage in stages:
        number = int(stage['stage_number'])
        if number == target_number or (not later_allowed and number > target_number) or _course_key(stage) != key:
            continue
        times = _driver_seconds(stage)
        own = times.get(driver_name, (None, None))[1]
        if own is None:
            continue
        ratios = [target_times[name][1] / seconds for name, (klass, seconds) in times.items()
                  if name != driver_name and klass == car_class and seconds
                  and target_times.get(name, (None, None))[1] is not None]
        if not ratios:
            continue
        ratio = median(ratios)
        estimates.append(own * ratio)
        passes.append({'stage': number, 'own_seconds': own, 'ratio': ratio, 'rival_count': len(ratios)})
        notes.append(f'SS{number} {format_manual_time(own)} × {ratio:.4f} '
                     f'({car_class} ortancası, {len(ratios)} pilot)')
    if not estimates:
        return None
    return mean(estimates), '; '.join(notes), passes


def _canonicalize_driver_names(rally_data):
    """Match entrants by door number; TOSFED spells one driver differently per list."""
    rally = deepcopy(rally_data)
    stages = rally.get('stages', [])
    rows = [e for s in stages for e in s.get('entrants') or []]
    rows += list(rally.get('entrants', [])) + [r for s in stages for r in s.get('results', [])]
    canonical = {}
    for row in rows:
        number = _car_number_key(row.get('car_number'))
        if number[0] == 0 and row.get('driver_name'):
            canonical.setdefault(number, row['driver_name'])
    for row in rows:
        name = canonical.get(_car_number_key(row.get('car_number')))
        if name:
            row['driver_name'] = name
    return rally


def estimate_field_for_driver(rally_data, driver_name, target_stage_number, *, all_completed_stages=False):
    """Whole-field estimate from the earlier (or all other) stages, or None."""
    car = next((_car_number_key(r.get('car_number')) for s in rally_data.get('stages', [])
                for r in s.get('results', [])
                if r.get('driver_name') == driver_name and _car_number_key(r.get('car_number'))[0] == 0), None)
    stages = _canonicalize_driver_names(rally_data).get('stages', [])
    times, classes, courses, name = {}, {}, {}, driver_name
    for stage in sorted(stages, key=lambda item: int(item['stage_number'])):
        number = int(stage['stage_number'])
        courses[number] = _course_key(stage)
        times[number] = {}
        for result in stage.get('results', []):
            driver = result.get('driver_name')
            if not driver:
                continue
            if car and _car_number_key(result.get('car_number')) == car:
                name = driver
            if result.get('car_class'):
                classes[driver] = result['car_class']
            seconds = finished_seconds(result)
            if seconds is not None:
                times[number][driver] = seconds
    target = int(target_stage_number)
    references = [n for n in times if (n != target if all_completed_stages else n < target)]
    return estimate_field_time(times, classes, name, target, references, courses)


def calculate_rally_tables(rally_data, prediction_service=None, *, retrospective_stage1=False,
                           all_completed_stages=False, notional_cars=None, details=None):
    """Return stage -> rows without writing predictions or official decisions.

    Roster metadata may come from any stage. Reference times always come from
    stages before the target by default. Explicit retrospective SS1 mode uses
    eligible later results for SS1 only, never the target's own time.
    ``all_completed_stages`` uses every finished stage except the target.
    ``notional_cars`` maps stage number -> door numbers whose published time
    there was hand-entered; those times stay visible but are never references.
    A ``details`` dict is filled with (stage, driver) -> the results behind that
    row, as keyword arguments for ``explain_methods``.
    """
    rally_data = _canonicalize_driver_names(rally_data)
    rally = deepcopy(rally_data)
    roster = {entry['driver_name']: dict(entry) for entry in rally.get('entrants', [])}
    stages = sorted(rally.get('stages', []), key=lambda item: int(item['stage_number']))
    for stage in stages:
        for result in stage.get('results', []):
            if result.get('driver_name'):
                entrant = roster.setdefault(result['driver_name'], {'driver_name': result['driver_name']})
                entrant.update({key: result[key] for key in ('car_number', 'car_class') if result.get(key)})

    # Use the selected leg's start list when published. The rally-wide union is
    # only a fallback for stages without an available start list.
    stage_rosters = {
        int(stage['stage_number']):
            {e['driver_name']: dict(e) for e in stage['entrants']}
            if 'entrants' in stage else roster
        for stage in stages
    }
    # Supply class metadata for entrants still on stage without inventing times.
    notional = {int(number): {_car_number_key(car) for car in cars}
                for number, cars in (notional_cars or {}).items()}
    for stage in stages:
        entries = stage_rosters[int(stage['stage_number'])]
        results = [r for r in stage.get('results', []) if r.get('driver_name') in entries]
        names = {row.get('driver_name') for row in results}
        excluded = notional.get(int(stage['stage_number']), set())
        stage['results'] = [
            row if finished_seconds(row) is not None and _car_number_key(row.get('car_number')) not in excluded
            else {**row, 'time_str': '', 'time_seconds': None}
            for row in results
        ] + [{**entry, 'time_str': ''} for name, entry in entries.items() if name not in names]

    # Whole-field method inputs: usable finishes only, so notional and super
    # rally times are never references here either.
    field_times = {int(s['stage_number']): {r['driver_name']: seconds for r in s.get('results', [])
                                            if r.get('driver_name') and (seconds := finished_seconds(r)) is not None}
                   for s in stages}
    field_classes = {name: entrant.get('car_class', '') for name, entrant in roster.items()}
    course_keys = {int(s['stage_number']): _course_key(s) for s in stages}

    lookup_cache = {}  # Shared by every cell of this snapshot only.
    tables = {}
    for original_stage, stage in zip(sorted(rally_data.get('stages', []), key=lambda s: int(s['stage_number'])), stages):
        number = int(stage['stage_number'])
        retrospective = retrospective_stage1 and number == 1 and not all_completed_stages
        show_used = retrospective or all_completed_stages
        actual = {row['driver_name']: row for row in original_stage.get('results', []) if row.get('driver_name')}
        rows = []
        for name, entrant in sorted(stage_rosters[number].items()):
            result = actual.get(name, {})
            seconds = finished_seconds(result)
            row = {
                'No': entrant.get('car_number', ''), 'Pilot': name,
                'Sınıf': result.get('car_class') or entrant.get('car_class', ''),
                'Gerçek Derece': format_manual_time(seconds) if seconds is not None else '—',
                'Km Bazlı': '—', 'Yüzde Bazlı': '—', 'Saha Bazlı': '—', 'Saha Aralığı (%90)': '—',
                'Saha Güveni': '—', 'Aynı Parkur': '—', 'Baz Tahmin': '—',
                'Referans': 0, 'Durum': 'Veri bekleniyor', 'Açıklama': '',
            }
            row['Süper Ralli Derecesi'] = result.get('time_str', '') if is_super_rally(result) else '—'
            row['Aynı Parkur Hesabı'] = '—'
            if _car_number_key(entrant.get('car_number')) in notional.get(number, set()):
                row['Açıklama'] = 'Bu etaptaki derece notional işaretli; hiçbir hesapta referans alınmaz. '
            used = {}  # What this row was calculated from.
            if details is not None:
                details[number, name] = used
            if is_copied_time(result):
                row['Açıklama'] += (f"Yayımlanan {result.get('time_str', '')} önceki geçişten verilmiş derece; "
                                    'gerçek derece sayılmadı. ')
            course = same_course_estimate(stages, stage, name, row['Sınıf'],
                                          later_allowed=all_completed_stages or retrospective)
            if course:
                row['Aynı Parkur'] = format_manual_time(course[0])
                row['Aynı Parkur Hesabı'] = course[1]
                used.update(course=course, car_class=row['Sınıf'])
            if show_used:
                row['Kullanılan Etaplar'] = '—'
            field = estimate_field_time(
                field_times, {**field_classes, name: row['Sınıf']}, name, number,
                [n for n in field_times if (n != number if show_used else n < number)
                 and not (retrospective and n <= 1)],
                course_keys)
            if field:
                used['field'] = field
                row.update({
                    'Saha Bazlı': format_manual_time(field.seconds),
                    'Saha Aralığı (%90)': f'{format_manual_time(field.low_seconds)} – '
                                          f'{format_manual_time(field.high_seconds)}',
                    'Saha Güveni': f'{FIELD_GRADE_LABELS[field.grade]} (±%{field.half_width_pct:.1f}, '
                                   f'{field.reference_count} etap, {field.rival_count} rakip)',
                })
            try:
                payload = build_manual_payload_from_rally(
                    rally, name, number, retrospective_stage1=retrospective,
                    all_completed_stages=all_completed_stages)
                estimate = calculate_manual_stage_estimate(payload['references'], payload['target'], payload['class_name'])
                used.update(payload=payload, manual=estimate)
                row.update({
                    'Km Bazlı': format_manual_time(estimate.km_based_prediction_seconds),
                    'Yüzde Bazlı': format_manual_time(estimate.percentage_prediction_seconds),
                    'Referans': estimate.used_stage_count,
                    'Durum': 'Hesaplandı', 'Açıklama': row['Açıklama'] + ' '.join(estimate.warnings),
                })
                if show_used:
                    row['Kullanılan Etaplar'] = ', '.join(r.label for r in estimate.reference_details)
                if retrospective:
                    row['Durum'] = 'Geriye dönük hesap'
                    row['Açıklama'] = 'SS1, sonraki etap sonuçlarından hesaplandı. ' + row['Açıklama']
            except ValueError as exc:
                row['Açıklama'] += str(exc)

            # Needs a finished same-class rival here and something known of the
            # driver; otherwise the cell stays empty instead of showing a guess.
            if prediction_service:
                try:
                    prediction = prediction_service.predict_live_stage(
                        rally_data=rally, driver_name=name, driver_class=row['Sınıf'],
                        predict_stage_num=number, surface=rally.get('surface') or 'gravel',
                        geo_features=None, log_prediction=False, lookup_cache=lookup_cache,
                    )
                    row['Baz Tahmin'] = format_manual_time(prediction['predicted_time_seconds'])
                    used['prediction'] = prediction
                    if row['Durum'] == 'Veri bekleniyor':
                        row['Durum'] = 'Yalnız baz tahmin'
                except BaselineUnavailable:
                    pass
                except Exception as exc:
                    row['Açıklama'] += f' Baz tahmin kullanılamadı: {exc}'
            if field and row['Durum'] == 'Veri bekleniyor':
                row['Durum'] = 'Yalnız saha tahmini'
            excluded = [int(s['stage_number']) for s in rally_data.get('stages', [])
                        if (show_used or int(s['stage_number']) <= number) and any(
                            r.get('driver_name') == name and is_super_rally(r)
                            for r in s.get('results', []))]
            if excluded:
                row['Açıklama'] += ' Süper ralli dereceleri hesap dışında: ' + ', '.join(f'SS{n}' for n in excluded) + '.'
            copied = [int(s['stage_number']) for s in rally_data.get('stages', [])
                      if int(s['stage_number']) != number and (show_used or int(s['stage_number']) < number) and any(
                          r.get('driver_name') == name and is_copied_time(r) for r in s.get('results', []))]
            if copied:
                row['Açıklama'] += (' Önceki geçişten verilmiş dereceler hesap dışında: '
                                    + ', '.join(f'SS{n}' for n in copied) + '.')
            rows.append(row)
        tables[number] = sort_stage_rows(rows, stage)
    return tables
