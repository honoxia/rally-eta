"""Public TOSFED rally catalog, with links validated before displaying them."""
from datetime import datetime
import re
from urllib.parse import urljoin, urlparse
import requests
from bs4 import BeautifulSoup

BASE = 'https://www.tosfedsonuc.org.tr'


def parse_rallies(html):
    soup = BeautifulSoup(html, 'html.parser')
    rallies = {}
    # 2026 redesign: h3.branch-race-name + <time>; before: h5.card-title + p.card-text.
    for heading in soup.select('h3.branch-race-name, h5.card-title'):
        link = heading.find('a', href=True)
        if not link:
            continue
        parsed = urlparse(urljoin(BASE, link['href']))
        match = re.fullmatch(r'/yaris/(\d+)/yarismadetay_front/', parsed.path)
        if parsed.netloc != 'www.tosfedsonuc.org.tr' or parsed.scheme != 'https' or not match:
            continue
        name = link.get_text(' ', strip=True)
        if not name:
            continue
        date = heading.parent.select_one('time, p.card-text')
        number = int(match[1])
        rallies[number] = dict(id=number, name=name,
            date=date.get_text(' ', strip=True) if date else '',
            url=f'{BASE}/yaris/{number}/ralli_etap_sonuclari/')
    return list(rallies.values())


def fetch_rallies(year):
    year = int(year)
    if not 2023 <= year <= datetime.now().year:
        raise ValueError('Geçersiz yarış yılı.')
    url = BASE + ('/ralli/' if year == datetime.now().year else f'/ralli/{year}')
    response = requests.get(url, timeout=15)
    response.raise_for_status()
    races = parse_rallies(response.content)
    if not races:
        raise ValueError('Bu yıl için okunabilir yarış listesi bulunamadı. Mevcut seçim korunuyor.')
    return races
