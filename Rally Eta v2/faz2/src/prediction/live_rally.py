"""Recalculate every stage and entrant from one consistent rally snapshot."""

from copy import deepcopy
import re
from src.prediction.result_eligibility import is_reference_result, is_super_rally

from src.prediction.manual_calculator import (
    build_manual_payload_from_rally,
    calculate_manual_stage_estimate,
    format_manual_time,
    parse_manual_time_input,
)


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


def calculate_rally_tables(rally_data, prediction_service=None, *, retrospective_stage1=False):
    """Return stage -> rows without writing predictions or official decisions.

    Roster metadata may come from any stage. Reference times always come from
    stages before the target by default. Explicit retrospective SS1 mode uses
    eligible later results for SS1 only, never the target's own time.
    """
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
    for stage in stages:
        entries = stage_rosters[int(stage['stage_number'])]
        results = [r for r in stage.get('results', []) if r.get('driver_name') in entries]
        names = {row.get('driver_name') for row in results}
        stage['results'] = [
            row if finished_seconds(row) is not None else {**row, 'time_str': '', 'time_seconds': None}
            for row in results
        ] + [{**entry, 'time_str': ''} for name, entry in entries.items() if name not in names]

    tables = {}
    for original_stage, stage in zip(sorted(rally_data.get('stages', []), key=lambda s: int(s['stage_number'])), stages):
        number = int(stage['stage_number'])
        retrospective = retrospective_stage1 and number == 1
        actual = {row['driver_name']: row for row in original_stage.get('results', []) if row.get('driver_name')}
        rows = []
        for name, entrant in sorted(stage_rosters[number].items()):
            result = actual.get(name, {})
            seconds = finished_seconds(result)
            row = {
                'No': entrant.get('car_number', ''), 'Pilot': name,
                'Sınıf': result.get('car_class') or entrant.get('car_class', ''),
                'Gerçek Derece': format_manual_time(seconds) if seconds is not None else '—',
                'Km Bazlı': '—', 'Yüzde Bazlı': '—', 'Baz Tahmin': '—',
                'Referans': 0, 'Durum': 'Veri bekleniyor', 'Açıklama': '',
            }
            row['Süper Ralli Derecesi'] = result.get('time_str', '') if is_super_rally(result) else '—'
            if retrospective:
                row['Kullanılan Etaplar'] = '—'
            try:
                payload = build_manual_payload_from_rally(
                    rally, name, number, retrospective_stage1=retrospective)
                estimate = calculate_manual_stage_estimate(payload['references'], payload['target'], payload['class_name'])
                row.update({
                    'Km Bazlı': format_manual_time(estimate.km_based_prediction_seconds),
                    'Yüzde Bazlı': format_manual_time(estimate.percentage_prediction_seconds),
                    'Referans': estimate.used_stage_count,
                    'Durum': 'Hesaplandı', 'Açıklama': ' '.join(estimate.warnings),
                })
                if retrospective:
                    row['Durum'] = 'Geriye dönük hesap'
                    row['Kullanılan Etaplar'] = ', '.join(r.label for r in estimate.reference_details)
                    row['Açıklama'] = 'SS1, sonraki etap sonuçlarından hesaplandı. ' + row['Açıklama']
            except ValueError as exc:
                row['Açıklama'] = str(exc)

            # A baseline requires at least one real previous result and a known
            # distance. Do not display default-history guesses before SS1.
            previous = any(
                int(s['stage_number']) < number and any(
                    r.get('driver_name') == name and finished_seconds(r) is not None
                    for r in s.get('results', [])
                ) for s in stages
            )
            if prediction_service and previous and float(stage.get('stage_length_km') or 0) > 0:
                try:
                    prediction = prediction_service.predict_live_stage(
                        rally_data=rally, driver_name=name, driver_class=row['Sınıf'],
                        predict_stage_num=number, surface=rally.get('surface') or 'gravel',
                        geo_features=None, log_prediction=False,
                    )
                    row['Baz Tahmin'] = format_manual_time(prediction['predicted_time_seconds'])
                    if row['Durum'] != 'Hesaplandı':
                        row['Durum'] = 'Yalnız baz tahmin'
                except Exception as exc:
                    row['Açıklama'] += f' Baz tahmin kullanılamadı: {exc}'
            excluded = [int(s['stage_number']) for s in rally_data.get('stages', [])
                        if (retrospective or int(s['stage_number']) <= number) and any(
                            r.get('driver_name') == name and is_super_rally(r)
                            for r in s.get('results', []))]
            if excluded:
                row['Açıklama'] += ' Süper ralli dereceleri hesap dışında: ' + ', '.join(f'SS{n}' for n in excluded) + '.'
            rows.append(row)
        tables[number] = sort_stage_rows(rows, stage)
    return tables
