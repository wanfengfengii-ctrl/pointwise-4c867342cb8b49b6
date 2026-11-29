import unittest

from tests.support import ApiError, Workday, scenario


class HandoverTests(unittest.TestCase):
    def test_frozen_handover(self):
        with Workday() as day:
            edition = day.add_edition('monday', '周一')
            day.add_reader('A', 'talk')
            day.add_reader('B', 'exhibit')
            first = day.send('M-A', 'monday', 'A')
            second = day.send('M-B', 'monday', 'B')
            before_delivery = day.front('/handovers', {'edition': 'monday'})
            self.assertNotIn('number', before_delivery)
            self.assertEqual([item['reason'] for item in before_delivery['unresolved']], ['pending_delivery', 'pending_delivery'])
            day.mail('/deliveries/round', {})
            signed = day.front('/handovers', {'edition': 'monday'})
            self.assertEqual(signed['status'], 'closed')
            self.assertEqual(signed['release'], edition)
            expected = [['A', first['receipt'], 'monday-talk', 1], ['B', second['receipt'], 'monday-exhibit', 1]]
            actual = [[item['reader'], item['dispatch']['receipt'], item['dispatch']['sections'][0]['articles'][0]['article'],
                       item['dispatch']['sections'][0]['articles'][0]['revision']] for item in signed['items']]
            self.assertEqual(actual, expected)
            self.assertEqual([item['delivery']['receipt'] for item in signed['items']], [first['receipt'], second['receipt']])
            day.front('/articles/revisions', {'article': 'monday-talk', 'title': '新讲座', 'body': '新版正文'})
            day.add_reader('C', 'talk')
            day.send('M-C', 'monday', 'C')
            day.reopen()
            replay = day.front('/handovers', number=signed['number'])
            self.assertEqual(replay, signed)
            self.assertEqual(day.front('/handovers', edition='monday'), signed)
            self.assertEqual(day.front('/handovers', {'edition': 'monday'}), signed)
            with self.assertRaises(ApiError) as missing:
                day.front('/handovers', number='missing')
            self.assertEqual(missing.exception.document, {'error': 'handover_not_found'})
            scenario('v7', {'edition': 'monday', 'requests_at_signing': ['M-A', 'M-B']}, expected, actual,
                     signed, replay, ['app/audit/reconcile.py', 'app/audit/closeout.py', 'app/audit/history.py'],
                     '以两封实际首执和手列稿件号、版本核对签单，再与签发时整份记录比较。')

    def test_delivery_failure_then_retry(self):
        with Workday() as day:
            day.add_edition('monday', '周一')
            day.add_reader('A', 'talk')
            accepted = day.send('M-A', 'monday', 'A')
            receipt = accepted['receipt']
            day.mail('/inboxes/fail-next', {'inbox': 'A-box'})
            failure = day.mail('/deliveries', {'receipt': receipt})
            self.assertEqual((failure['status'], failure['attempts']), ('retryable', 1))
            self.assertEqual(day.receipt('M-A'), accepted)
            self.assertEqual(day.inbox('A'), [])
            work = day.mail('/backlog')['items']
            self.assertEqual([(item['receipt'], item['sequence'], item['status']) for item in work],
                             [(receipt, accepted['sequence'], 'retryable')])
            pending = day.front('/handovers', {'edition': 'monday'})
            self.assertEqual(pending, {'edition': 'monday', 'status': 'pending_closeout', 'reason': 'unresolved',
                                       'unresolved': [{'request': 'M-A', 'reader': 'A', 'receipt': receipt, 'reason': 'retryable'}]})
            with self.assertRaises(ApiError) as absent:
                day.front('/handovers', edition='monday')
            self.assertEqual(absent.exception.status, 404)
            day.reopen()
            retry = day.mail('/deliveries/round', {})['results']
            self.assertEqual(len(retry), 1)
            self.assertEqual((retry[0]['status'], retry[0]['attempts'], retry[0]['receipt']), ('delivered', 2, receipt))
            self.assertEqual(day.mail('/deliveries', {'receipt': receipt}), retry[0])
            self.assertEqual(day.mail('/backlog')['items'], [])
            self.assertEqual([(item['receipt'], item['body']) for item in day.inbox('A')], [(receipt, accepted['body'])])
            closed = day.front('/handovers', {'edition': 'monday'})
            self.assertEqual(closed['status'], 'closed')
            self.assertEqual(closed['items'][0]['delivery'], retry[0])
            scenario('v8', {'failure_inbox': 'A-box', 'receipt': receipt}, ['retryable', 'pending_closeout'],
                     [failure['status'], pending['status']], {'inbox_count': 1, 'handover': 'closed'},
                     {'inbox_count': len(day.inbox('A')), 'handover': closed['status']},
                     ['app/mail/backlog.py', 'app/mail/delivery.py', 'app/audit/closeout.py'],
                     '一次设定的收件箱失败不能生成实投证据，随后同执只登记一次实投。')

    def test_new_request_during_reconciliation_requires_a_new_check(self):
        with Workday() as day:
            day.add_edition('monday', '周一')
            day.add_reader('A', 'talk')
            day.add_reader('B', 'exhibit')
            a = day.send('M-A', 'monday', 'A')
            day.mail('/deliveries', {'receipt': a['receipt']})
            with day.paused_call('delivery', a['receipt'], lambda: day.front('/handovers', {'edition': 'monday'})) as (_, future):
                b = day.send('M-B', 'monday', 'B')
                self.assertEqual(b['status'], 'accepted')
            pending = future.result()
            self.assertEqual(pending, {'edition': 'monday', 'status': 'pending_closeout', 'reason': 'scope_changed',
                                       'unresolved': [{'request': 'M-B', 'reader': 'B', 'reason': 'scope_changed'}]})
            day.mail('/deliveries', {'receipt': b['receipt']})
            signed = day.front('/handovers', {'edition': 'monday'})
            self.assertEqual([item['request'] for item in signed['items']], ['M-A', 'M-B'])

    def test_unavailable_delivery_evidence_is_not_a_completed_item(self):
        with Workday() as day:
            day.add_edition('monday', '周一')
            day.add_reader('A', 'talk')
            accepted = day.send('M-A', 'monday', 'A')
            day.stop_station()
            pending = day.front('/handovers', {'edition': 'monday'})
            self.assertNotIn('number', pending)
            self.assertEqual(pending['unresolved'], [{'reader': 'A', 'receipt': accepted['receipt'],
                                                     'reason': 'delivery_unavailable', 'request': 'M-A'}])
            day.start_station()
            with self.assertRaises(ApiError) as missing:
                day.mail('/deliveries', {'receipt': 'R-unknown'})
            self.assertEqual(missing.exception.document, {'error': 'receipt_not_found'})
            self.assertEqual(day.inbox('A'), [])
