"""Strict parsing: clock/start messages and uncertain results never become OK."""
from datetime import datetime
from hashlib import sha256
import re


def normalize_group(text):
    return ' '.join(str(text).split())


def group_stages(group):
    """Use only an explicit stage prefix, never arbitrary numbers in a name."""
    match = re.match(r'^\s*(?:ÖE|OE|SS)\s*-?\s*(\d{1,3}(?:\s*[/\-]\s*\d{1,3})*)(?=\s|$)',
                     normalize_group(group), re.IGNORECASE)
    return {int(number) for number in re.findall(r'\d+', match[1])} if match else set()


def milliseconds(text):
    match = re.fullmatch(r'(\d{1,3})[:.]([0-5]\d)[:.,](\d{1,3})', text.strip())
    if not match:
        raise ValueError('Derece dakika:saniye.ondalık biçiminde olmalı.')
    minutes, seconds, fraction = match.groups()
    return (int(minutes) * 60 + int(seconds)) * 1000 + int(fraction.ljust(3, '0'))


def display_time(value):
    minutes, rest = divmod(value, 60000)
    seconds, fraction = divmod(rest, 1000)
    return f'{minutes:02}:{seconds:02}.{fraction:03}'.rstrip('0') + ('0' if fraction == 0 else '')


def parse_finish(text):
    # Accept the punctuation variants used by the timing desk, but keep the
    # whole-message check. This turns e.g. ``4,8;54,0`` into a valid timing
    # line while still rejecting prose, starts, phone numbers and wall-clock
    # messages.
    text = re.sub(r'(?<=\d);(?=\d{2}[,:]\d{1,3}\s*$)', ':', str(text or '').strip())
    match = re.fullmatch(
        r'\s*(?:(?:stop|finiş|finis)\s+)?#?(\d{1,3})'
        r'(?:\s*[,;=\-]\s*|\s+(?:(?:numara|numaralı|nolu|no\.?|no\s*lu)\s+)?)'
        r'(\d{1,3}[:.][0-5]\d[:.,]\d{1,3})\s*', text, re.IGNORECASE,
    )
    if not match or int(match[1]) < 1:
        return None
    return {'car': int(match[1]), 'ms': milliseconds(match[2])}


def message_time(metadata):
    # WhatsApp's pre-plain-text metadata follows the account language, not the
    # browser locale. Ambiguous slash dates fail closed instead of swapping days.
    metadata = re.sub('[\u200e\u200f\u202a-\u202e]', '', metadata).replace('\u202f', ' ')
    match = re.match(r'\[(\d{1,2}:\d{2}(?::\d{2})?(?:\s*[AP]M)?),\s*([^\]]+)\]', metadata, re.I)
    if not match:
        return None
    clock, date = match.groups()
    formats = ['%d.%m.%Y', '%Y-%m-%d']
    if '/' in date:
        parts = date.split('/')
        if len(parts) != 3:
            return None
        try:
            a, b = int(parts[0]), int(parts[1])
        except ValueError:
            return None
        if a == b or a > 12:
            formats = ['%d/%m/%Y']
        elif b > 12:
            formats = ['%m/%d/%Y']
        else:
            return None
    clock_formats = ['%H:%M', '%H:%M:%S', '%I:%M %p', '%I:%M:%S %p']
    for df in formats:
        for tf in clock_formats:
            try:
                return datetime.strptime(date + ' ' + clock.upper(), df + ' ' + tf)
            except ValueError:
                pass
    return None


def collect_messages(existing, messages, since, valid_cars=None, until=None):
    def in_window(when):
        return when.date() == since.date() and when >= since and (until is None or when < until)

    records = {key: value for key, value in existing.items()
               if in_window(datetime.fromisoformat(value['at']))}
    ignored = 0
    allowed = {int(str(car).strip().lstrip('#')) for car in (valid_cars or ())
               if str(car).strip().lstrip('#').isdigit()}
    for message in messages:
        identity = message.get('id')
        when = message_time(message.get('meta', ''))
        if not when or not identity:
            ignored += 1
            continue
        identity = sha256(identity.encode()).hexdigest()
        # An edited message may stop being a valid finish time. Remove the old
        # reading for the same message ID before validating its new content.
        records.pop(identity, None)
        if not in_window(when):
            continue
        parsed = parse_finish(message.get('text', ''))
        if parsed and allowed and parsed['car'] not in allowed:
            ignored += 1
            continue
        if parsed:
            records[identity] = dict(parsed, at=when.isoformat())
    return records, ignored


def compare(records, results):
    whatsapp = {}
    for record in records.values():
        whatsapp.setdefault(record['car'], set()).add(record['ms'])
    official = {}
    for result in results:
        number = str(result.get('car_number', '')).lstrip('#')
        if number.isdigit():
            official[int(number)] = result
    rows = []
    for car in sorted(whatsapp.keys() | official.keys()):
        times = whatsapp.get(car, set())
        result = official.get(car, {})
        actual = None
        if result.get('status', '').upper() in ('OK', 'FINISHED'):
            try:
                actual = milliseconds(result.get('time_str', ''))
            except ValueError:
                pass
        delta = None
        if len(times) > 1:
            status = 'conflict'
        elif not times:
            status = 'whatsapp_wait'
        elif actual is None:
            status = 'tosfed_status' if result.get('status') not in (None, 'OK', 'FINISHED') else 'tosfed_wait'
        else:
            delta = next(iter(times)) - actual
            status = 'ok' if delta == 0 else 'different'
        rows.append(dict(car=car, driver=result.get('driver_name', ''),
                         whatsapp=' / '.join(display_time(t) for t in sorted(times)),
                         official=display_time(actual) if actual is not None else result.get('time_str', ''),
                         difference_ms=delta, status=status))
    return rows
