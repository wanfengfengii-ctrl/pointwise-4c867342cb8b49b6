import unittest

from tests.bundle_fixture import BundleFixture
from tests.support import ApiError, scenario, section_topics


class BundleTests(unittest.TestCase):
    def _register(self, day):
        m, t = day.register_sample()
        self.assertEqual(m['status'], 'no_sections')
        self.assertEqual(t['status'], 'no_sections')
        for topic in ('talk', 'exhibit'):
            day.front('/subscriptions', {'reader': 'A', 'topic': topic})
        return m, t

    def test_single_letter_for_two_editions(self):
        with BundleFixture() as day:
            self._register(day)
            delivered = day.bundle('G', ['M', 'T'])
            self.assertEqual(delivered['status'], 'accepted')
            self.assertEqual(delivered['requests'], ['M', 'T'])
            self.assertEqual([member['request'] for member in delivered['members']], ['M', 'T'])
            self.assertEqual([member['edition'] for member in delivered['members']], ['monday', 'tuesday'])
            self.assertIn('receipt', delivered)
            self.assertEqual(day.bundle_state('G'), delivered)
            self.assertEqual(day.bundle('G', ['M', 'T']), delivered)
            # Members recover the same shared receipt through the original single endpoints.
            late_m = day.send('M', 'monday', 'A')
            late_t = day.send('T', 'tuesday', 'A')
            for member in (late_m, late_t):
                self.assertEqual(member['bundle'], 'G')
                self.assertEqual(member['receipt'], delivered['receipt'])
            self.assertEqual([section_topics(m) for m in (late_m, late_t)], [['talk'], ['exhibit']])
            self.assertEqual(day.receipt('M'), late_m)
            # Exactly one pending delivery for the whole letter.
            backlog = day.mail('/backlog')['items']
            self.assertEqual([item['receipt'] for item in backlog], [delivered['receipt']])
            self.assertEqual(backlog[0]['bundle'], 'G')
            self.assertIsNone(backlog[0]['request'])
            sent = day.mail('/deliveries', {'receipt': delivered['receipt']})
            self.assertEqual(sent['status'], 'delivered')
            entries = day.inbox('A')
            self.assertEqual(len(entries), 1)
            self.assertEqual(entries[0]['receipt'], delivered['receipt'])
            self.assertEqual(entries[0]['bundle'], 'G')
            self.assertEqual([member['request'] for member in entries[0]['members']], ['M', 'T'])
            scenario('b1', {'bundle': 'G', 'requests': ['M', 'T']},
                     {'members': ['M', 'T'], 'inbox_count': 1},
                     {'members': [m['request'] for m in delivered['members']], 'inbox_count': len(entries)},
                     delivered['body'], entries[0]['body'],
                     ['app/mail/bundles.py', 'app/mail/envelopes.py', 'app/mail/delivery.py'],
                     '同一收件人的两期原单合并为一封信，站端只产生一份首执和一笔待投。')

    def test_conflict_when_original_already_accepted(self):
        with BundleFixture() as day:
            self._register(day)
            first = day.send('M', 'monday', 'A')
            self.assertEqual(first['status'], 'accepted')
            conflict = day.bundle('G', ['M', 'T'])
            self.assertEqual(conflict['status'], 'conflict')
            self.assertEqual(conflict['conflicts'], ['M'])
            self.assertNotIn('receipt', conflict)
            # Neither member reserved: T still ships on its own.
            self.assertEqual(day.send('T', 'tuesday', 'A')['status'], 'accepted')
            self.assertEqual(day.mail('/backlog')['items'][0]['receipt'], first['receipt'])
            self.assertIsNone(day.receipt('M').get('bundle'))

    def test_no_sections_returns_whole_group(self):
        with BundleFixture() as day:
            day.register_sample()
            day.front('/subscriptions', {'reader': 'A', 'topic': 'talk'})
            rejected = day.bundle('G', ['M', 'T'])
            self.assertEqual(rejected['status'], 'no_sections')
            self.assertEqual(rejected['empty_requests'], ['T'])
            self.assertNotIn('receipt', rejected)
            # M still dispatches alone with its own receipt.
            alone = day.send('M', 'monday', 'A')
            self.assertEqual(alone['status'], 'accepted')
            self.assertIsNone(alone.get('bundle'))

    def test_conflicting_parameters_and_unknown_members(self):
        with BundleFixture() as day:
            self._register(day)
            day.bundle('G', ['M', 'T'])
            with self.assertRaises(ApiError) as changed:
                day.bundle('G', ['T', 'M'])
            self.assertEqual((changed.exception.status, changed.exception.document['error']),
                             (409, 'bundle_conflict'))
            with self.assertRaises(ApiError) as missing:
                day.bundle('G2', ['M', 'unknown'])
            self.assertEqual(missing.exception.status, 404)
            with self.assertRaises(ApiError) as single:
                day.bundle('G3', ['M'])
            self.assertEqual(single.exception.document, {'error': 'invalid_requests'})
            with self.assertRaises(ApiError) as absent:
                day.bundle_state('missing')
            self.assertEqual(absent.exception.status, 404)

    def test_console_rejects_bundle_into_closed_edition(self):
        with BundleFixture() as day:
            self._register(day)
            day.send('M', 'monday', 'A')
            day.send('T', 'tuesday', 'A')
            day.mail('/deliveries/round', {})
            signed = day.front('/handovers', {'edition': 'monday'})
            self.assertEqual(signed['status'], 'closed')
            with self.assertRaises(ApiError) as closed:
                day.bundle('G', ['M', 'T'])
            self.assertEqual((closed.exception.status, closed.exception.document['error']),
                             (409, 'edition_closed'))
            # Existing single-request and closed handover endpoints still replay.
            self.assertEqual(day.send('M', 'monday', 'A'), day.receipt('M'))
            self.assertEqual(day.front('/handovers', number=signed['number']), signed)

    def test_bundle_survives_lost_station_reply(self):
        with BundleFixture() as day:
            self._register(day)
            day.lose_reply('bundle', 'G')
            pending = day.bundle('G', ['M', 'T'])
            self.assertEqual(pending['status'], 'pending')
            self.assertNotIn('receipt', pending)
            self.assertEqual(day.mail('/bundles', bundle='G')['status'], 'accepted')
            day.reopen()
            recovered = day.bundle_state('G')
            self.assertEqual(recovered['status'], 'accepted')
            self.assertEqual(day.bundle('G', ['M', 'T']), recovered)
            self.assertEqual(day.receipt('M')['receipt'], recovered['receipt'])

    def test_pending_bundle_blocks_handover_until_delivered(self):
        with BundleFixture() as day:
            self._register(day)
            accepted = day.bundle('G', ['M', 'T'])
            monday = day.front('/handovers', {'edition': 'monday'})
            self.assertEqual(monday['status'], 'pending_closeout')
            self.assertNotIn('number', monday)
            self.assertEqual(monday['unresolved'],
                             [{'request': 'M', 'reader': 'A', 'reason': 'pending_delivery',
                               'receipt': accepted['receipt'], 'bundle': 'G'}])
            day.mail('/deliveries', {'receipt': accepted['receipt']})
            monday = day.front('/handovers', {'edition': 'monday'})
            tuesday = day.front('/handovers', {'edition': 'tuesday'})
            self.assertEqual(monday['status'], 'closed')
            self.assertEqual(tuesday['status'], 'closed')
            self.assertEqual(monday['items'][0]['delivery']['receipt'], accepted['receipt'])
            self.assertEqual(tuesday['items'][0]['delivery']['receipt'], accepted['receipt'])
            self.assertEqual(monday['items'][0]['delivery']['delivery_order'],
                             tuesday['items'][0]['delivery']['delivery_order'])
            self.assertEqual(monday['items'][0]['dispatch']['bundle'], 'G')

    def test_bundle_registered_during_reconciliation_blocks_signing(self):
        with BundleFixture() as day:
            day.register_sample()
            day.add_reader('B', 'talk')
            day.send('M', 'monday', 'A')
            day.send('T', 'tuesday', 'A')
            b = day.send('MB', 'monday', 'B')
            day.mail('/deliveries', {'receipt': b['receipt']})
            with day.paused_call('delivery', b['receipt'],
                                 lambda: day.front('/handovers', {'edition': 'monday'})) as (_, future):
                day.front('/subscriptions', {'reader': 'A', 'topic': 'talk'})
                day.front('/subscriptions', {'reader': 'A', 'topic': 'exhibit'})
                day.bundle('G', ['M', 'T'])
            first = future.result()
            self.assertNotIn('number', first)
            blocked = day.front('/handovers', {'edition': 'monday'})
            self.assertEqual(blocked['status'], 'pending_closeout')
            self.assertNotIn('number', blocked)
            self.assertEqual(blocked['unresolved'][0]['reason'], 'pending_delivery')
            self.assertEqual(blocked['unresolved'][0]['bundle'], 'G')

    def test_bundle_rejects_mixed_readers_and_repeated_editions(self):
        with BundleFixture() as day:
            self._register(day)
            day.add_reader('B', 'talk', 'exhibit')
            day.send('MB', 'monday', 'B')
            # M is reader A, MB is reader B: mixed readers.
            with self.assertRaises(ApiError) as mixed:
                day.bundle('G', ['M', 'MB'])
            self.assertEqual((mixed.exception.status, mixed.exception.document['error']),
                             (400, 'bundle_readers_differ'))
            # Two requests for the same edition can never be bundled.
            day.send('M2', 'monday', 'A')
            with self.assertRaises(ApiError) as repeated:
                day.bundle('G2', ['M', 'M2'])
            self.assertEqual((repeated.exception.status, repeated.exception.document['error']),
                             (400, 'bundle_editions_repeat'))


    def test_stale_zero_section_closeout_cannot_sign_after_bundle(self):
        with BundleFixture() as day:
            day.add_article('monday-talk', 'talk', '周一', '周一稿')
            day.front('/editions', {'edition': 'monday', 'selection': [
                {'topic': 'talk', 'articles': [{'article': 'monday-talk'}]}]})
            day.add_article('tuesday-exhibit', 'exhibit', '周二', '周二稿')
            day.front('/editions', {'edition': 'tuesday', 'selection': [
                {'topic': 'exhibit', 'articles': [{'article': 'tuesday-exhibit'}]}]})
            day.add_reader('A')
            day.add_reader('B', 'talk')
            self.assertEqual(day.send('M', 'monday', 'A')['status'], 'no_sections')
            b = day.send('MB', 'monday', 'B')
            day.mail('/deliveries', {'receipt': b['receipt']})
            self.assertEqual(day.send('T', 'tuesday', 'A')['status'], 'no_sections')
            with day.paused_call('delivery', b['receipt'],
                                 lambda: day.front('/handovers', {'edition': 'monday'})) as (_, future):
                day.front('/subscriptions', {'reader': 'A', 'topic': 'talk'})
                day.front('/subscriptions', {'reader': 'A', 'topic': 'exhibit'})
                accepted = day.bundle('G', ['M', 'T'])
                self.assertEqual(accepted['status'], 'accepted')
            refused = future.result()
            self.assertEqual(refused['status'], 'pending_closeout')
            self.assertNotIn('number', refused)
            # The bundle is accepted but not delivered, so the edition stays unclosed.
            blocked = day.front('/handovers', {'edition': 'monday'})
            self.assertEqual(blocked['status'], 'pending_closeout')
            self.assertNotIn('number', blocked)
            self.assertEqual(blocked['unresolved'][0]['bundle'], 'G')
            self.assertEqual(blocked['unresolved'][0]['reason'], 'pending_delivery')
            day.mail('/deliveries', {'receipt': accepted['receipt']})
            signed = day.front('/handovers', {'edition': 'monday'})
            self.assertEqual(signed['status'], 'closed')
            self.assertEqual(signed['items'][0]['delivery']['receipt'], accepted['receipt'])

    def test_new_bundle_rejected_after_edition_signed(self):
        with BundleFixture() as day:
            self._register(day)
            day.send('M', 'monday', 'A')
            day.send('T', 'tuesday', 'A')
            day.mail('/deliveries/round', {})
            day.front('/handovers', {'edition': 'monday'})
            with self.assertRaises(ApiError) as closed:
                day.bundle('G', ['M', 'T'])
            self.assertEqual((closed.exception.status, closed.exception.document['error']),
                             (409, 'edition_closed'))


if __name__ == '__main__':
    unittest.main()
