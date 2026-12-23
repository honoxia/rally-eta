from datetime import datetime
from pathlib import Path
import json
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch
from urllib.request import Request, urlopen
from urllib.error import HTTPError

from src.timing_watch.comparison import collect_messages, compare, message_time, milliseconds, parse_finish
from src.timing_watch.server import Watch, make_server, read_official, validated_config
from src.timing_watch.safari import read_messages


CONFIG = dict(url='https://www.tosfedsonuc.org.tr/yaris/224/ralli_etap_sonuclari/',
              stage=1, group='ÖE1/4 PO Maxima Neticeler', since='2026-09-19T10:00')


def message(text='15, 10:01.7', identity='msg-1', at='11:23', day='19.09.2026'):
    return dict(id=identity, meta=f'[{at}, {day}] Sender: ', text=text)


def stage(time='10:01:7', number=1):
    return dict(stage_name=f'ÖE-{number}', stage_number=number,
                results=[dict(car_number='#15', driver_name='Pilot', time_str=time, status='OK')])


class ParsingTests(unittest.TestCase):
    def test_finish_formats_and_no_clock_start_or_prose(self):
        for text in ['15, 10:01.7', 'Stop 15 10.01,7', 'Finiş #15 10:01.700',
                     '15 10:01:7']:
            self.assertEqual(parse_finish(text), dict(car=15, ms=601700))
        self.assertEqual(parse_finish('4, 8;54,0'), dict(car=4, ms=534000))
        for text in ['Start 15 11:12', '15 nolu 11:12', '15, 10:01', '+90 555 111 2233',
                     '15, 10:99.7', 'Örnek: 15, 10:01.7', '15, 10:01.7\n16, 11:01.7']:
            self.assertIsNone(parse_finish(text))

    def test_precision_is_exact_not_rounded(self):
        self.assertEqual(milliseconds('10:01:7'), milliseconds('10:01.700'))
        self.assertNotEqual(milliseconds('10:01.701'), milliseconds('10:01.7'))

    def test_evofone_stop_messages_with_hyphen(self):
        for text, car, ms in [('Stop\n35-4.11.7', 35, 251700),
                              ('Stop\n42-4.07.9', 42, 247900),
                              ('35 - 4:11,7', 35, 251700)]:
            with self.subTest(text=text):
                self.assertEqual(parse_finish(text), {'car': car, 'ms': ms})
        for text in ['Start\n41 15:52', 'Start\n44-15:54',
                     'Start\n35-4.11.7', '35-15:52', '35--4.11.7',
                     'Stop\n35-4.11.7\n42-4.07.9', '35-4.11.7 olabilir']:
            with self.subTest(text=text):
                self.assertIsNone(parse_finish(text))
        records, _ = collect_messages({}, [message('Stop\n35-4.11.7')],
                                      datetime(2026, 9, 19, 10))
        result = dict(car_number='#35', time_str='4:11.7', status='OK')
        self.assertEqual(compare(records, [result])[0]['status'], 'ok')

    def test_numbered_finish_messages_keep_start_times_out(self):
        for text, car, ms in [('2 numara 5:46,5', 2, 346500),
                              ('11 numara 5:57,4', 11, 357400),
                              ('41 numara 7:57,7', 41, 477700),
                              ('44 numara 10:37,6', 44, 637600),
                              ('Stop #2 nolu 5:46,500', 2, 346500),
                              ('2 NO. 5:46.5', 2, 346500)]:
            with self.subTest(text=text):
                self.assertEqual(parse_finish(text), {'car': car, 'ms': ms})
        for text in ['2 nolu 11:30', '11 numara 11:32', '2 numara 11:30 start',
                     'Start 2 numara 5:46,5', '0 numara 6:59,1',
                     '2 numara 5:46,5 olabilir', '2 numara 5:46,5\n11 numara 5:57,4']:
            with self.subTest(text=text):
                self.assertIsNone(parse_finish(text))
        records, _ = collect_messages({}, [message('2 numara 5:46,5'),
            message('2 nolu 11:30', identity='start')], datetime(2026, 9, 19, 10))
        self.assertEqual(len(records), 1)
        result = dict(car_number='#2', driver_name='Pilot', time_str='5:44.9', status='OK')
        self.assertEqual(compare(records, [result])[0]['difference_ms'], 1600)

    def test_dates_fail_closed_when_ambiguous(self):
        for date in ['19.09.2026', '9/19/2026', '19/9/2026', '2026-09-19']:
            self.assertEqual(message_time(f'[11:23, {date}] A: '), datetime(2026,9,19,11,23))
        for date in ['9/10/2026', 'bad/date/year', '31.02.2026']:
            self.assertIsNone(message_time(f'[11:23, {date}] A: '))

    def test_stage_time_window_edits_and_duplicates(self):
        since=datetime(2026,9,19,12)
        records, ignored=collect_messages({}, [message(), message(identity='old', day='18.09.2026'),
              message(identity='new', at='12:30'), message(identity='new', at='12:30')], since)
        self.assertEqual(len(records),1)
        self.assertEqual(ignored,0)
        records,_=collect_messages(records,[message('15, 10:02.1',identity='new',at='12:30')],since)
        self.assertEqual(next(iter(records.values()))['ms'],602100)
        records,_=collect_messages(records,[message('Start 15 12:30',identity='new',at='12:30')],since)
        self.assertEqual(records,{})

    def test_shared_group_end_time_excludes_second_stage_and_cached_records(self):
        messages = [message('15, 3:01.7', identity='ss7', at='10:01'),
                    message('15, 4:01.7', identity='ss10', at='14:00')]
        since, until = datetime(2026, 9, 19, 10), datetime(2026, 9, 19, 14)
        all_records, _ = collect_messages({}, messages, since)
        self.assertEqual(compare(all_records, [])[0]['status'], 'conflict')
        records, _ = collect_messages(all_records, messages, since, until=until)
        self.assertEqual([r['ms'] for r in records.values()], [181700])
        later, _ = collect_messages({}, messages, until)
        self.assertEqual([r['ms'] for r in later.values()], [241700])

    def test_official_car_allowlist_discards_wrong_steward_number(self):
        records, ignored = collect_messages(
            {}, [message('15, 10:01.7'), message('999, 10:02.0', identity='wrong')],
            datetime(2026, 9, 19, 10), valid_cars=['#15', '#16'])
        self.assertEqual(sorted(record['car'] for record in records.values()), [15])
        self.assertEqual(ignored, 1)

    def test_wait_match_mismatch_conflict_and_nonfinish(self):
        records,_=collect_messages({},[message()],datetime(2026,9,19,10))
        self.assertEqual(compare(records,[])[0]['status'],'tosfed_wait')
        self.assertEqual(compare(records,stage()['results'])[0]['status'],'ok')
        self.assertEqual(compare(records,stage('10:01:8')['results'])[0]['difference_ms'],-100)
        self.assertEqual(compare({},stage()['results'])[0]['status'],'whatsapp_wait')
        dnf=stage()['results'];dnf[0]['status']='DNF'
        self.assertEqual(compare(records,dnf)[0]['status'],'tosfed_status')
        records,_=collect_messages(records,[message('15, 10:02.0',identity='second')],datetime(2026,9,19,10))
        self.assertEqual(compare(records,stage()['results'])[0]['status'],'conflict')


class WatchTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.reader=Mock(return_value=dict(group=CONFIG['group'],messages=[message()]))
        self.official=Mock(return_value=stage())
        self.watch=Watch(self.temp.name,self.reader,self.official)
        self.watch.configure(CONFIG)

    def tearDown(self):
        self.temp.cleanup()

    def test_persistence_failures_and_recovery(self):
        self.watch.cycle()
        self.assertEqual(self.watch.snapshot()['rows'][0]['status'],'ok')
        self.reader.side_effect=RuntimeError('Wrong chat')
        self.official.side_effect=RuntimeError('Offline')
        self.watch.cycle()
        s=self.watch.snapshot()
        self.assertEqual(s['wa_error'],'Wrong chat')
        self.assertEqual(s['tos_error'],'Offline')
        self.assertEqual(s['rows'][0]['status'],'ok')
        other=Watch(self.temp.name,self.reader,self.official)
        other.configure(CONFIG)
        self.assertEqual(len(other.records),1)
        cache=other.cache_path().read_text()
        self.assertNotIn('Sender',cache)
        self.assertNotIn('msg-1',cache)
        self.reader.side_effect=None;self.official.side_effect=None
        self.official.return_value=stage('10:01:8')
        self.watch.cycle()
        self.assertEqual(self.watch.snapshot()['rows'][0]['status'],'different')
        self.assertFalse(self.watch.snapshot()['wa_error'])

    def test_change_stage_discards_inflight_and_old_messages(self):
        def change(group):
            self.watch.configure(dict(CONFIG,stage=4,since='2026-09-19T12:00'))
            return dict(group=group,messages=[message()])
        self.reader.side_effect=change
        self.watch.cycle()
        self.assertEqual(self.watch.snapshot()['rows'],[])
        self.assertIsNone(self.watch.wa_at)
        self.reader.side_effect=None;self.official.return_value=stage(number=4)
        self.watch.cycle()
        self.assertEqual(self.watch.snapshot()['rows'][0]['status'],'whatsapp_wait')

    def test_wrong_group_or_stage_never_produces_ok(self):
        self.reader.return_value=dict(group='Another chat',messages=[message()])
        self.official.return_value=stage(number=4)
        self.watch.cycle()
        self.assertEqual(self.watch.snapshot()['rows'],[])
        self.assertTrue(self.watch.wa_error and self.watch.tosfed_error)

    def test_pause_ignores_request_inflight(self):
        def pause(group):
            self.watch.pause()
            return dict(group=group,messages=[message()])
        self.reader.side_effect=pause
        self.watch.cycle()
        self.assertEqual(self.watch.snapshot()['rows'],[])

    def test_private_network_urls_rejected(self):
        for url in ['http://localhost/yaris/224/ralli_etap_sonuclari/',
                    'https://www.tosfedsonuc.org.tr.evil.com/yaris/224/ralli_etap_sonuclari/',
                    'https://user@www.tosfedsonuc.org.tr/yaris/224/ralli_etap_sonuclari/']:
            with self.assertRaises(ValueError): validated_config(dict(CONFIG,url=url))

    def test_group_stage_mismatch_rejected_without_changing_active_watch(self):
        self.watch.cycle()
        before = self.watch.snapshot()
        with self.assertRaisesRegex(ValueError, 'ÖE11'):
            self.watch.configure(dict(CONFIG, group='ÖE 7-10 Evofone Neticeler', stage=11))
        self.assertEqual(self.watch.snapshot(), before)
        for group, numbers in [('ÖE 7-10 Evofone Neticeler', [7, 10]),
                               ('ÖE9/12 ETİ SSS / Banaz Powerstage Neticeler', [9, 12]),
                               ('ÖE 8-11 Sektör KYK Yapı Kimyasalları- Neticeler', [8, 11])]:
            for number in numbers:
                self.assertEqual(validated_config(dict(CONFIG, group=group, stage=number))['stage'], number)

    def test_end_time_validation_and_separate_stage_window_cache(self):
        for until in ['2026-09-19T09:00', '2026-09-19T10:00',
                      '2026-09-20T14:00', '2026-09-19T14:00+03:00']:
            with self.assertRaises(ValueError):
                validated_config(dict(CONFIG, until=until))
        old_path = self.watch.cache_path()
        self.reader.return_value['messages'] = [message(at='11:23'), message(identity='late', at='14:00')]
        self.watch.configure(dict(CONFIG, until='2026-09-19T14:00'))
        self.watch.cycle()
        self.assertNotEqual(self.watch.cache_path(), old_path)
        self.assertEqual(len(self.watch.records), 1)

    def test_http_dashboard_token_host_and_actions(self):
        server=make_server(self.watch,0)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        base=f'http://127.0.0.1:{server.server_port}'
        try:
            import re
            html=urlopen(base).read().decode()
            token=re.search("const token='([^']+)'",html)[1]
            with self.assertRaises(HTTPError): urlopen(base+'/api/state')
            with self.assertRaises(HTTPError): urlopen(Request(base,headers={'Host':'evil.example'}))
            headers={'X-Watch-Token':token,'Content-Type':'application/json'}
            urlopen(Request(base+'/api/start',data=json.dumps(CONFIG).encode(),headers=headers)).close()
            self.watch.cycle()
            data=json.load(urlopen(Request(base+'/api/state',headers=headers)))
            self.assertEqual(data['rows'][0]['status'],'ok')
            urlopen(Request(base+'/api/pause',data=b'{}',headers=headers)).close()
            self.assertFalse(self.watch.running)
        finally:
            server.shutdown();server.server_close();thread.join()

    def test_safari_permission_message_and_no_shell_execution(self):
        with patch('src.timing_watch.safari.subprocess.run') as run:
            run.return_value=Mock(returncode=1,stderr='Allow JavaScript from Apple Events')
            with self.assertRaisesRegex(RuntimeError,'Apple Events'): read_messages('Group')
            self.assertEqual(run.call_args.args[0],['/usr/bin/osascript','-'])
            self.assertNotIn('shell',run.call_args.kwargs)
            self.assertIn('set lastResult to "{\\"error\\"',run.call_args.kwargs['input'])

    def test_history_reader_keeps_overlapping_middle_windows(self):
        def window(top, ids):
            return dict(group=CONFIG['group'], scrollTop=top, scrollHeight=2000,
                        clientHeight=500, messages=[message(identity=i) for i in ids])
        windows = [window(800, ['last']), window(400, ['middle', 'last']),
                   window(0, ['first', 'middle']), window(0, ['first', 'middle']),
                   window(0, ['first', 'middle'])]
        with patch('src.timing_watch.safari._read_visible', side_effect=windows), \
             patch('src.timing_watch.safari._run_javascript') as javascript, \
             patch('src.timing_watch.safari.time.sleep'):
            result = read_messages(CONFIG['group'])
        self.assertEqual({m['id'] for m in result['messages']}, {'first', 'middle', 'last'})
        self.assertIn('p.scrollTop -', javascript.call_args_list[0].args[0])
        self.assertIn('p.scrollTop = p.scrollHeight', javascript.call_args_list[-1].args[0])

    def test_empty_official_stage_is_valid_but_wrong_stage_is_not(self):
        html='<table><tr><th>ÖE-1 Test - 10km</th></tr></table>'
        response=Mock(content=html.encode(),is_redirect=False)
        with patch('src.timing_watch.server.TOSFEDSonucScraper') as cls:
            from src.scraper.tosfed_sonuc_scraper import TOSFEDSonucScraper
            real=TOSFEDSonucScraper();real.session=Mock()
            real.session.get.return_value=response;cls.return_value=real
            self.assertEqual(read_official(CONFIG)['results'],[])
            with self.assertRaises(RuntimeError):read_official(dict(CONFIG,stage=4))


if __name__=='__main__':unittest.main()
