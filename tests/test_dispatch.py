import unittest

from tests.support import ApiError, Workday, scenario, section_topics


class DispatchTests(unittest.TestCase):
    def test_personalized_delivery(self):
        with Workday() as day:
            day.add_edition('monday', '周一')
            day.add_reader('A', 'talk')
            day.add_reader('B', 'exhibit')
            b = day.send('M-B', 'monday', 'B')
            a = day.send('M-A', 'monday', 'A')
            expected = {'A': ['talk'], 'B': ['exhibit']}
            actual = {'A': section_topics(a), 'B': section_topics(b)}
            self.assertEqual(actual, expected)
            self.assertEqual(a['body'], '[讲座]\n讲座\n周一讲座')
            self.assertEqual(b['body'], '[展讯]\n展讯\n周一展讯')
            self.assertEqual(day.inbox('A'), [])
            self.assertEqual([item['receipt'] for item in day.mail('/backlog')['items']], [b['receipt'], a['receipt']])
            round_results = day.mail('/deliveries/round', {})['results']
            self.assertEqual([item['receipt'] for item in round_results], [b['receipt'], a['receipt']])
            deliveries = {reader: [section_topics(item) for item in day.inbox(reader)] for reader in ('A', 'B')}
            self.assertEqual(deliveries, {'A': [['talk']], 'B': [['exhibit']]})
            scenario('v3', {'edition': 'monday', 'topics': expected}, expected, actual,
                     {'A': [['talk']], 'B': [['exhibit']]}, deliveries,
                     ['app/dispatch/compose.py', 'app/mail/acceptance.py', 'app/mail/delivery.py'],
                     '用手列逐人订阅与固定刊次的交集，投递序按 B、A 的实际站端提交先后。')

    def test_no_active_section(self):
        with Workday() as day:
            day.add_edition('monday', '周一')
            day.add_reader('A', 'talk')
            self.assertEqual(day.withdraw('W-A', 'A', 'talk')['status'], 'confirmed')
            outcome = day.send('M-A', 'monday', 'A')
            self.assertEqual(outcome, {'status': 'no_sections', 'request': 'M-A', 'edition': 'monday', 'reader': 'A'})
            self.assertEqual(day.receipt('M-A'), outcome)
            direct = day.mail('/acceptances', {'request': 'M-A', 'edition': 'monday', 'reader': 'A', 'sections': []})
            self.assertEqual(direct['status'], 'no_sections')
            self.assertNotIn('receipt', direct)
            self.assertEqual(day.accepted('M-A')['eligible'], [])
            self.assertEqual(day.mail('/backlog')['items'], [])
            self.assertEqual(day.inbox('A'), [])
            closed = day.front('/handovers', {'edition': 'monday'})
            self.assertEqual([(item['state'], item['dispatch']) for item in closed['items']], [('no_sections', outcome)])
            scenario('v4', {'request': 'M-A', 'withdrawn': ['talk']}, 'no_sections', outcome['status'],
                     [], day.inbox('A'), ['app/dispatch/queue.py', 'app/mail/acceptance.py', 'app/audit/reconcile.py'],
                     '唯一订阅已失效，人工交集为空，无成功首执、原信或实投，交班以核实的零栏结清。')

    def test_committed_reply_lost(self):
        with Workday() as day:
            day.add_edition('monday', '周一')
            day.add_edition('tuesday', '周二')
            day.add_reader('A', 'talk', 'exhibit')
            day.add_reader('B', 'talk')
            day.lose_reply('accept', 'M-A')
            pending = day.send('M-A', 'monday', 'A')
            self.assertEqual(pending['status'], 'pending')
            self.assertNotIn('receipt', pending)
            original = day.accepted('M-A')
            self.assertEqual(original['status'], 'accepted')
            self.assertEqual(section_topics(original), ['talk', 'exhibit'])
            day.reopen()
            recovered = day.receipt('M-A')
            self.assertEqual(recovered, original)
            self.assertEqual(day.send('M-A', 'monday', 'A'), original)
            for edition, reader in [('monday', 'B'), ('tuesday', 'A')]:
                with self.subTest(edition=edition, reader=reader):
                    with self.assertRaises(ApiError) as conflict:
                        day.send('M-A', edition, reader)
                    self.assertEqual((conflict.exception.status, conflict.exception.document['error']), (409, 'dispatch_conflict'))
            with self.assertRaises(ApiError) as station_conflict:
                day.mail('/acceptances', {'request': 'M-A', 'edition': 'monday', 'reader': 'B', 'sections': []})
            self.assertEqual(station_conflict.exception.document, {'error': 'dispatch_conflict'})
            backlog = day.mail('/backlog')['items']
            self.assertEqual([item['receipt'] for item in backlog], [original['receipt']])
            self.assertEqual(day.inbox('A'), [])
            scenario('v5', {'lost_after_station_commit': 'M-A'}, original, recovered,
                     [original['receipt']], [item['receipt'] for item in backlog],
                     ['app/mail/envelopes.py', 'app/dispatch/status.py', 'app/dispatch/registry.py'],
                     '在丢回包后直接读取站端固定信件，以该原件核对通讯台复领和唯一待投项。')

    def test_withdrawal_across_two_editions(self):
        with Workday() as day:
            day.add_edition('monday', '周一')
            day.add_edition('tuesday', '周二')
            day.add_reader('A', 'talk', 'exhibit')
            day.add_reader('B', 'talk', 'exhibit')
            day.lose_reply('accept', 'M-A')
            first = day.send('M-A', 'monday', 'A')
            self.assertEqual(first['status'], 'pending')
            self.assertNotIn('receipt', first)
            original = day.accepted('M-A')
            self.assertEqual(section_topics(original), ['talk', 'exhibit'])
            with day.paused_call('accept', 'T-A', lambda: day.send('T-A', 'tuesday', 'A')) as (old_draft, future):
                self.assertEqual(section_topics(old_draft), ['talk', 'exhibit'])
                self.assertEqual(day.accepted('T-A')['status'], 'ready')
                confirmed = day.withdraw('W-A', 'A', 'talk')
                self.assertEqual(confirmed['status'], 'confirmed')
            late = future.result()
            day.reopen()
            monday = day.receipt('M-A')
            tuesday = day.send('T-A', 'tuesday', 'A')
            other = day.send('T-B', 'tuesday', 'B')
            station_tuesday = day.accepted('T-A')
            expected = {
                'monday': original, 'late': 'pending', 'tuesday_topics': ['exhibit'],
                'tuesday_body': '[展讯]\n展讯\n周二展讯', 'other_topics': ['talk', 'exhibit'],
            }
            actual = {
                'monday': monday, 'late': late['status'], 'tuesday_topics': section_topics(station_tuesday),
                'tuesday_body': station_tuesday.get('body'), 'other_topics': section_topics(other),
            }
            self.assertEqual(actual, expected, 'WITHDRAWAL_HANDOFF_MISMATCH')
            self.assertEqual(tuesday, station_tuesday)
            self.assertEqual(day.send('T-A', 'tuesday', 'A'), tuesday)
            with self.assertRaises(ApiError) as changed:
                day.withdraw('W-A', 'B', 'talk')
            self.assertEqual(changed.exception.document, {'error': 'withdrawal_conflict'})
            self.assertEqual(day.withdraw('W-A', 'A', 'talk'), confirmed)
            day.mail('/deliveries/round', {})
            delivered = {'A': [section_topics(mail) for mail in day.inbox('A')],
                         'B': [section_topics(mail) for mail in day.inbox('B')]}
            expected_delivered = {'A': [['talk', 'exhibit'], ['exhibit']], 'B': [['talk', 'exhibit']]}
            self.assertEqual(delivered, expected_delivered)
            self.assertEqual(day.inbox('A')[0]['receipt'], original['receipt'])
            scenario('v6', {'lost': 'M-A', 'paused': 'T-A', 'withdrawal': 'W-A', 'topic': 'talk'},
                     expected, actual, expected_delivered, delivered,
                     ['app/subscriptions/withdrawals.py', 'app/dispatch/status.py', 'app/mail/acceptance.py'],
                     '周一原件由提交后的独立站端读取确定，周二正文和逐人收件箱按退订事件与固定刊次手列。')

    def test_withdrawal_before_first_acceptance(self):
        with Workday() as day:
            day.add_edition('monday', '周一')
            day.add_reader('A', 'talk', 'exhibit')
            with day.paused_call('accept', 'M-A', lambda: day.send('M-A', 'monday', 'A')) as (draft, future):
                self.assertEqual(section_topics(draft), ['talk', 'exhibit'])
                self.assertEqual(day.withdraw('W-A', 'A', 'talk')['status'], 'confirmed')
            self.assertEqual(future.result()['status'], 'pending')
            self.assertEqual(day.mail('/backlog')['items'], [])
            sent = day.send('M-A', 'monday', 'A')
            self.assertEqual(sent['body'], '[展讯]\n展讯\n周一展讯')
            self.assertEqual(day.accepted('M-A')['sections'], sent['sections'])

    def test_withdrawal_pending_after_lost_confirmation(self):
        with Workday() as day:
            day.add_edition('monday', '周一')
            day.add_reader('A', 'talk', 'exhibit')
            day.lose_reply('withdraw', 'W-A')
            pending = day.withdraw('W-A', 'A', 'talk')
            self.assertEqual(pending['status'], 'pending')
            day.reopen()
            self.assertEqual(day.front('/withdrawals', withdrawal='W-A'), pending)
            sent = day.send('M-A', 'monday', 'A')
            self.assertEqual(section_topics(sent), ['exhibit'])
            self.assertEqual(day.withdraw('W-A', 'A', 'talk')['status'], 'confirmed')
            with self.assertRaises(ApiError) as blocked:
                day.front('/subscriptions', {'reader': 'A', 'topic': 'talk'})
            self.assertEqual(blocked.exception.document, {'error': 'topic_withdrawn'})

    def test_authority_unavailable_before_receipt_is_known(self):
        with Workday() as day:
            day.add_edition('monday', '周一')
            day.add_reader('A', 'talk')
            day.lose_reply('accept', 'M-A')
            self.assertEqual(day.send('M-A', 'monday', 'A')['status'], 'pending')
            original = day.accepted('M-A')
            day.stop_station()
            self.assertEqual(day.receipt('M-A'), {'request': 'M-A', 'edition': 'monday', 'reader': 'A', 'status': 'pending'})
            with self.assertRaises(ApiError) as unknown:
                day.receipt('unknown')
            self.assertEqual(unknown.exception.status, 404)
            self.assertEqual(day.withdraw('W-A', 'A', 'talk')['status'], 'pending')
            day.start_station()
            self.assertEqual(day.receipt('M-A'), original)
            self.assertEqual(day.withdraw('W-A', 'A', 'talk')['status'], 'confirmed')

    def test_zero_sections_can_be_rechecked_on_explicit_retry(self):
        with Workday() as day:
            day.add_edition('monday', '周一')
            day.add_reader('A')
            self.assertEqual(day.send('M-A', 'monday', 'A')['status'], 'no_sections')
            day.front('/subscriptions', {'reader': 'A', 'topic': 'exhibit'})
            self.assertEqual(day.receipt('M-A')['status'], 'pending')
            self.assertEqual(section_topics(day.send('M-A', 'monday', 'A')), ['exhibit'])

    def test_station_requires_the_complete_frozen_candidate(self):
        with Workday() as day:
            edition = day.add_edition('monday', '周一')
            day.add_reader('A', 'talk', 'exhibit')
            with day.paused_call('accept', 'M-A', lambda: day.send('M-A', 'monday', 'A')) as (draft, future):
                partial = {**draft, 'sections': edition['sections'][:1]}
                result = day.mail('/acceptances', partial)
                self.assertEqual(result['status'], 'stale_draft')
                self.assertNotIn('receipt', result)
                altered = {**draft, 'sections': [{**edition['sections'][0], 'body': '改写'}, edition['sections'][1]]}
                self.assertEqual(day.mail('/acceptances', altered)['status'], 'stale_draft')
                self.assertEqual(day.mail('/backlog')['items'], [])
            self.assertEqual(section_topics(future.result()), ['talk', 'exhibit'])

    def test_unknown_subjects_leave_no_dispatch(self):
        with Workday() as day:
            day.add_edition('monday', '周一')
            day.add_reader('A')
            cases = [
                (lambda: day.front('/subscriptions', {'reader': 'B', 'topic': 'talk'}), 'reader_not_found'),
                (lambda: day.front('/subscriptions', {'reader': 'A', 'topic': 'music'}), 'unknown_topic'),
                (lambda: day.send('unknown-edition', 'friday', 'A'), 'edition_not_found'),
                (lambda: day.send('unknown-reader', 'monday', 'B'), 'reader_not_found'),
            ]
            for call, error in cases:
                with self.subTest(error=error):
                    with self.assertRaises(ApiError) as rejected:
                        call()
                    self.assertEqual(rejected.exception.document, {'error': error})
            self.assertEqual(day.front('/handovers', {'edition': 'monday'})['reason'], 'no_requests')
