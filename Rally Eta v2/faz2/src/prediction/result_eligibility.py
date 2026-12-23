"""Stage-result eligibility shared by live and URL-based calculations."""
import re


def is_super_rally(result):
    status = str(result.get('status') or '').strip().upper()
    if result.get('is_super_rally') is True or status in ('R', 'SR', 'SUPER_RALLY', 'RESTART'):
        return True
    # Also recognize snapshots made before the scraper separated the R badge.
    return bool(re.fullmatch(r'#?\d+\s*(?:R|SR)',
                             str(result.get('car_number') or '').strip(), re.I))


def is_reference_result(result):
    return not is_super_rally(result) and str(result.get('status') or '').upper() in ('', 'OK', 'FINISHED')
