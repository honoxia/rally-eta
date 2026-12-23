import unittest
from unittest.mock import Mock, patch

import requests
from bs4 import BeautifulSoup

from src.scraper.tosfed_sonuc_scraper import ResultsNotPublishedError, TOSFEDSonucScraper


URL = 'https://www.tosfedsonuc.org.tr/yaris/224/ralli_etap_sonuclari/'
HEADER = '''<title>E1 - TOSFED</title><ul class="text-center">
<li>Petrol Ofisi Maxima 2026 Türkiye Ralli Şampiyonası - 5</li>
<li>Eskişehir Rallisi</li><li>18 - 20 Eylül 2026</li></ul>
<h1>Geçici Neticeler / Provisional Results</h1>'''
ROW = '''<tr><td>1</td><td>37</td><td>Pilot A<br>Co Pilot</td>
<td>TUR</td><td>K3</td><td>Team<br>Car</td><td>10:12.3<br>80 km/h</td><td></td></tr>'''


def page(rows=''):
    return HEADER + '''<table><thead><tr><th colspan="8">ÖE-1 Test - 13.77km</th></tr>
<tr><th>Sıra</th><th>No</th><th>Pilot</th><th>Uyruk</th><th>S/K</th>
<th>Takım</th><th>Zaman/Hız</th><th>Fark</th></tr></thead><tbody>''' + rows + '''</tbody></table>
<table><tr><th>Sıradaki Araçlar</th></tr>''' + ROW * 4 + '</table>'


def response(html, status=200):
    return Mock(status_code=status, content=html.encode('utf-8'))


class TosfedScraperTests(unittest.TestCase):
    def setUp(self):
        self.scraper = TOSFEDSonucScraper()

    def test_combined_crew_column_and_leg_specific_start_lists(self):
        def startlist(entries):
            return '<table><tr><th>Sıra</th><th>No</th><th>Yarışmacı</th><th>Pilot / Co-Pilot</th><th>Uyruk</th><th>Otomobil</th><th>S/K</th></tr>' + ''.join(
                f'<tr><td>{i}</td><td>{number}</td><td>Team</td><td><ul><li><img/> {name}</li><li>Co {name}</li></ul></td><td>TUR</td><td>Car</td><td>K3</td></tr>'
                for i, (number, name) in enumerate(entries, 1)) + '</table>'
        day1 = startlist([(37, 'Pilot A'), (38, 'Pilot B')])
        day2 = startlist([(37, 'Pilot A'), (38, 'Pilot B'), (41, 'Pilot Later'), (41, 'Pilot Later')])
        from src.neticeler.startlist_parser import StartlistParser
        parser = StartlistParser()
        crew = parser._parse_startlist_table(BeautifulSoup(day1, 'html.parser'))
        parser.session.close()
        self.assertEqual([e['driver_name'] for e in crew], ['Pilot A', 'Pilot B'])
        self.assertEqual(crew[0]['co_driver_name'], 'Co Pilot A')
        html = page(ROW) + '<a id="et1">1</a><a id="et3">3</a>' + (
            '<a href="/yaris/224/1/startlist_ralli_gun1_print/">Day 1</a>'
            '<a href="/yaris/224/3/startlist_ralli_gun2_print/">Day 2</a>')
        with patch.object(self.scraper.session, 'get', side_effect=[response(html), response(day1), response(day2)]), patch(
            'src.scraper.tosfed_sonuc_scraper.requests.get', return_value=response(page(ROW).replace('ÖE-1', 'ÖE-3'))):
            data = self.scraper.fetch_live_snapshot(URL)
        self.assertNotIn('roster_warning', data)
        self.assertEqual([e['car_number'] for e in data['stages'][0]['entrants']], [37, 38])
        self.assertEqual([e['car_number'] for e in data['stages'][1]['entrants']], [37, 38, 41])

    def test_unavailable_later_leg_does_not_reuse_first_leg_roster(self):
        html = page(ROW) + ('<a id="et1">1</a><a id="et3">3</a>'
            '<a href="/yaris/224/1/startlist_ralli_gun1_print/">Day 1</a>'
            '<a href="/yaris/224/3/startlist_ralli_gun2_print/">Day 2</a>')
        starters = '<table><tr><th>No</th><th>Pilot</th><th>Co-Pilot</th><th>Uyruk</th><th>Otomobil</th><th>S/K</th></tr>' + (
            '<tr><td>37</td><td>Pilot A</td><td>Co</td><td>TUR</td><td>Car</td><td>K3</td></tr>'
            '<tr><td>38</td><td>Pilot B</td><td>Co</td><td>TUR</td><td>Car</td><td>K3</td></tr></table>')
        with patch.object(self.scraper.session, 'get', side_effect=[response(html), response(starters), requests.ConnectionError()]), patch(
            'src.scraper.tosfed_sonuc_scraper.requests.get', return_value=response(page(ROW).replace('ÖE-1', 'ÖE-3'))):
            data = self.scraper.fetch_live_snapshot(URL)
        self.assertEqual(len(data['stages'][0]['entrants']), 2)
        self.assertNotIn('entrants', data['stages'][1])

    def test_restart_badge_keeps_result_but_marks_it_ineligible(self):
        for badge in ('R', 'SR'):
            html = ROW.replace('<td>37</td>', f'<td><ul><li>#17</li><li><b>{badge}</b></li></ul></td>')
            out = '<ul><li><h6>DNF - ÖE1</h6></li><li><ul><li><h6>#17</h6></li><li>Pilot A</li><li>Yol Dışı</li></ul></li></ul>' if badge == 'R' else ''
            soup = BeautifulSoup(page(html) + out, 'html.parser')
            stage = self.scraper._parse_stage_table(self.scraper._select_results_table(soup))
            result = stage['results'][0]
            self.assertEqual(result['car_number'], '#17')
            self.assertEqual(result['time_str'], '10:12.3')
            self.assertEqual(result['status'], 'SUPER_RALLY')
            self.assertTrue(result['is_super_rally'])
        normal = self.scraper._parse_result_row(BeautifulSoup(ROW, 'html.parser').tr)
        self.assertEqual(normal['status'], 'OK')
        self.assertFalse(normal['is_super_rally'])

    def test_restart_real_finish_is_valid_and_other_stage_retirement_is_ignored(self):
        from src.prediction.live_rally import calculate_rally_tables
        from src.prediction.result_eligibility import is_reference_result
        html = ROW.replace('<td>37</td>', '<td><ul><li>#1</li><li><b>R</b></li></ul></td>')
        html = html.replace('10:12.3', '09:40:0')
        def out(number, car):
            return f'<ul><li><h6>DNF - ÖE{number}</h6></li><li><ul><li><h6>#{car}</h6></li><li>Pilot</li></ul></li><li><h6>DSQ - ÖE{number}</h6></li></ul>'
        soup = BeautifulSoup(page(html).replace('ÖE-1', 'ÖE-6') + out(5, 1) + out(6, 14), 'html.parser')
        stage = self.scraper._parse_stage_table(self.scraper._select_results_table(soup))
        row = stage['results'][0]
        self.assertEqual(row['car_number'], '#1')
        self.assertTrue(row['is_restart'])
        self.assertFalse(row['is_super_rally'])
        self.assertEqual(row['status'], 'OK')
        self.assertTrue(is_reference_result(row))
        tables = calculate_rally_tables({'stages': [stage]})
        self.assertEqual(tables[6][0]['Gerçek Derece'], '09:40:000')
        self.assertEqual(tables[6][0]['Süper Ralli Derecesi'], '—')
        for status in ('DNS', 'DNF', 'DSQ'):
            with self.subTest(status=status):
                soup = BeautifulSoup(page(html) + out(1, 1).replace('DNF', status), 'html.parser')
                assigned = self.scraper._parse_stage_table(self.scraper._select_results_table(soup))
                self.assertFalse(is_reference_result(assigned['results'][0]))

    def test_new_domain_and_results_with_larger_queue(self):
        with patch.object(self.scraper.session, 'get', side_effect=[
            response(page(ROW)), response(page(ROW)), response('', 404),
            response('', 404), response('', 404),
        ]) as get:
            data = self.scraper.fetch_rally_from_url(URL + '?etp=1')
        self.assertTrue(get.call_args_list[0].args[0].startswith('https://www.tosfedsonuc.org.tr/'))
        self.assertEqual(data['rally_name'], 'Eskişehir Rallisi')
        self.assertEqual(data['suggested_stage'], 1)
        self.assertEqual(len(data['stages']), 1)
        self.assertEqual(data['stages'][0]['stage_length_km'], 13.77)
        self.assertEqual(len(data['stages'][0]['results']), 1)
        self.assertEqual(data['stages'][0]['results'][0]['time_str'], '10:12.3')

    def test_empty_stage_is_not_replaced_by_queue_or_overall(self):
        with patch.object(self.scraper.session, 'get', return_value=response(page())):
            with self.assertRaisesRegex(ResultsNotPublishedError, 'finiş dereceleri'):
                self.scraper.fetch_rally_from_url(URL)
        overall = BeautifulSoup('<table><tr><th>Genel Klasman</th></tr>' + ROW + '</table>', 'html.parser')
        self.assertIsNone(self.scraper._select_results_table(overall))

    def test_not_started_page_has_specific_message(self):
        with patch.object(self.scraper.session, 'get', return_value=response(
            HEADER + '<h4>Yarış Henüz Başlamadı</h4>'
        )) as get:
            with self.assertRaisesRegex(ResultsNotPublishedError, 'henüz başlamadı'):
                self.scraper.fetch_rally_from_url(URL)
        self.assertEqual(get.call_count, 1)

    def test_network_failure_is_not_reported_as_unpublished_results(self):
        with patch.object(self.scraper.session, 'get', return_value=response(page())):
            with self.assertRaises(ResultsNotPublishedError):
                self.scraper.fetch_rally_from_url(URL)
        with patch.object(self.scraper.session, 'get', side_effect=requests.ConnectionError):
            self.assertIsNone(self.scraper.fetch_rally_from_url(URL))

    def test_repeated_default_stage_is_not_recorded_as_later_stages(self):
        with patch.object(self.scraper.session, 'get', return_value=response(page(ROW))):
            data = self.scraper.fetch_rally_from_url(URL)
        self.assertEqual([stage['stage_number'] for stage in data['stages']], [1])

    def test_unknown_host_is_never_fetched(self):
        with patch.object(self.scraper.session, 'get', return_value=response(page(ROW))) as get:
            self.scraper.fetch_rally_from_url('http://127.0.0.1/yaris/224/')
        self.assertTrue(all(call.args[0].startswith('https://www.tosfedsonuc.org.tr/') for call in get.call_args_list))

    def test_legacy_host_is_preferred_and_plain_stage_header_still_parses(self):
        with patch.object(self.scraper.session, 'get', return_value=response(page(ROW))) as get:
            self.scraper.fetch_rally_from_url('https://sonuc.tosfed.org.tr/yaris/171/')
        self.assertTrue(get.call_args_list[0].args[0].startswith('https://sonuc.tosfed.org.tr/'))
        self.assertEqual(self.scraper._parse_stage_header('SS7 Test 10,5km')[1:], (7, 10.5))

    def test_stage_header_without_number_takes_it_from_the_page_title(self):
        # Bursa 2026 published headers like "PETROL OFİSİ MAXIMA - 1 - 15.2km".
        html = page(ROW).replace('ÖE-1 Test - 13.77km', 'PETROL OFİSİ MAXIMA - 1 - 15.2km').replace(
            '<title>E1 - TOSFED</title>', '<title>E2 - TOSFED</title>')
        stage, _ = self.scraper._parse_live_page(BeautifulSoup(html, 'html.parser'))
        self.assertEqual((stage['stage_number'], stage['stage_length_km']), (2, 15.2))
        self.assertEqual(stage['stage_name'], 'PETROL OFİSİ MAXIMA - 1 - 15.2km')
        self.assertEqual(len(stage['results']), 1)

    def test_time_assigned_from_the_class_best_is_never_a_finish(self):
        def row(number, name, time, badge='', klass='K3'):
            return (f'<tr><td>1</td><td>{number}{badge}</td><td>{name}</td><td>TUR</td><td>{klass}</td>'
                    f'<td>Team</td><td>{time}</td><td></td></tr>')
        html = page(row(1, 'Best', '10:00:5') + row(2, 'Assigned', '15:00:5', 'R') + row(3, 'Unmarked', '15:00:5')
                    + row(4, 'Ten', '20:00:5', 'R') + row(5, 'Real', '15:00:6', 'R')
                    + row(6, 'Other class', '15:00:5', 'R', 'K1'))
        soup = BeautifulSoup(html, 'html.parser')
        stage = self.scraper._parse_stage_table(self.scraper._select_results_table(soup))
        self.assertEqual({r['driver_name'] for r in stage['results'] if r['status'] == 'SUPER_RALLY'},
                         {'Assigned', 'Unmarked', 'Ten'})

    def test_unnumbered_headers_work_on_the_print_page_in_both_download_paths(self):
        # Bursa 2026: no stage number in the header, "Etap 3 - Neticeler" in the title.
        def bursa(number, title):
            retired = (f'<ul><li><h6>DNS - ÖE{number}</h6></li><li><ul><li><h6>#38</h6></li><li>B</li></ul></li></ul>')
            assigned = ROW.replace('<td>37</td>', '<td>38R</td>').replace('Pilot A', 'Pilot B').replace('10:12.3', '16:40.0')
            return (page(ROW + assigned).replace('ÖE-1 Test - 13.77km', f'REMED - {number} - 23.12km').replace(
                '<title>E1 - TOSFED</title>', f'<title>{title}</title>') + retired
                + ''.join(f'<a id="et{n}">{n}</a>' for n in range(1, 4)))
        starters = ('<table><tr><th>Sıra</th><th>No</th><th>Pilot</th><th>Co-Pilot</th><th>Uyruk</th><th>S/K</th></tr>'
                    '<tr><td>1</td><td>37</td><td>Pilot A</td><td>Co</td><td>TUR</td><td>K3</td></tr>'
                    '<tr><td>2</td><td>38</td><td>Pilot B</td><td>Co</td><td>TUR</td><td>K3</td></tr></table>')
        link = '<a href="/yaris/224/1/startlist_ralli_gun1_print/">Start</a>'
        for print_title in ('Etap {} - Neticeler - Bursa', 'Neticeler'):
            def get(url, **kwargs):
                if 'startlist' in url:
                    return response(starters)
                number = int(url.split('etp=')[1]) if 'etp=' in url else 1
                title = print_title.format(number) if '_print/' in url else f'E{number} - TOSFED'
                return response(bursa(number, title) + link)
            with self.subTest(title=print_title), patch.object(self.scraper.session, 'get', side_effect=get), patch(
                    'src.scraper.tosfed_sonuc_scraper.requests.get', side_effect=get):
                live = self.scraper.fetch_live_snapshot(URL)
                self.assertEqual([[r['status'] for r in s['results']] for s in live['stages']],
                                 [['OK', 'SUPER_RALLY']] * 3)
                decision = self.scraper.fetch_rally_from_url(URL)
                self.assertEqual([[r['status'] for r in s['results']] for s in decision['stages']],
                                 [['OK', 'SUPER_RALLY']] * 3)

    def test_live_snapshot_keeps_empty_stages_and_queue_entrants(self):
        html = page() + ''.join(f'<a id="et{n}">Etap-{n}</a>' for n in range(1, 6))

        def stage_response(url, **kwargs):
            number = int(url.split('etp=')[1])
            # A populated SS5 must be read even after three empty stages.
            return response(page(ROW if number == 5 else '').replace('ÖE-1', f'ÖE-{number}'))

        with patch.object(self.scraper.session, 'get', return_value=response(html)), patch(
            'src.scraper.tosfed_sonuc_scraper.requests.get', side_effect=stage_response,
        ) as get:
            data = self.scraper.fetch_live_snapshot(URL)
        self.assertEqual(len(data['stages']), 5)
        self.assertEqual(get.call_count, 4)
        self.assertEqual(data['stages'][0]['results'], [])
        self.assertEqual(len(data['stages'][4]['results']), 1)
        self.assertEqual(data['entrants'], [{'driver_name': 'Pilot A', 'car_number': '37', 'car_class': 'K3'}])
        self.assertNotIn('time_str', data['entrants'][0])

    def test_live_snapshot_does_not_copy_redirected_stage_times(self):
        html = page(ROW) + '<a id="et1">1</a><a id="et2">2</a>'
        with patch.object(self.scraper.session, 'get', return_value=response(html)), patch(
            'src.scraper.tosfed_sonuc_scraper.requests.get', return_value=response(html),
        ):
            data = self.scraper.fetch_live_snapshot(URL)
        self.assertEqual(data['stages'][1]['results'], [])
        self.assertEqual(data['stages'][1]['stage_number'], 2)

    def test_live_snapshot_includes_startlist_drivers_without_any_results(self):
        html = page() + '<a id="et1">1</a><a href="/yaris/224/1/startlist_ralli_gun1_print/">Start</a>'
        startlist = '''<table><tr><th>Sıra</th><th>No</th><th>Pilot</th><th>Co-Pilot</th>
        <th>Uyruk</th><th>S/K</th></tr>
        <tr><td>1</td><td>99</td><td>Not On Stage</td><td>Co</td><td>TUR</td><td>K2</td></tr>
        <tr><td>2</td><td>100</td><td>Another Driver</td><td>Co</td><td>TUR</td><td>K1</td></tr></table>'''
        with patch.object(self.scraper.session, 'get', side_effect=[response(html), response(startlist)]):
            data = self.scraper.fetch_live_snapshot(URL)
        self.assertEqual({entrant['driver_name'] for entrant in data['entrants']},
                         {'Pilot A', 'Not On Stage', 'Another Driver'})
        self.assertNotIn('roster_warning', data)
        self.assertEqual(data['stages'][0]['results'], [])

    def test_live_snapshot_rejects_partial_network_failure(self):
        html = page(ROW) + '<a id="et1">1</a><a id="et2">2</a>'
        with patch.object(self.scraper.session, 'get', return_value=response(html)), patch(
            'src.scraper.tosfed_sonuc_scraper.requests.get', side_effect=requests.Timeout,
        ):
            with self.assertRaises(requests.Timeout):
                self.scraper.fetch_live_snapshot(URL)

    def test_live_snapshot_not_started_and_unknown_host(self):
        with patch.object(self.scraper.session, 'get', return_value=response(
            HEADER + '<h4>Yarış Henüz Başlamadı</h4>'
        )):
            data = self.scraper.fetch_live_snapshot(URL)
        self.assertEqual(data['stages'], [])
        with patch.object(self.scraper.session, 'get') as get:
            with self.assertRaises(ValueError):
                self.scraper.fetch_live_snapshot('http://localhost/yaris/224/')
        get.assert_not_called()


if __name__ == '__main__':
    unittest.main()
