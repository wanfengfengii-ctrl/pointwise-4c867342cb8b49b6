import unittest

from demo import run_day


class WorkdayTests(unittest.TestCase):
    def test_editor_to_next_shift(self):
        result = run_day()
        self.assertEqual(result['withdrawal']['status'], 'confirmed')
        self.assertEqual(result['initial_console_state'], 'pending')
        self.assertEqual(result['late_console_state'], 'pending')
        self.assertEqual(result['monday_original'], result['monday_recovered'])
        self.assertEqual(result['pending_handover']['unresolved'][0]['reason'], 'retryable')
        self.assertEqual(result['monday_handover']['status'], 'closed')
        self.assertEqual(result['tuesday_handover']['status'], 'closed')
        self.assertEqual(result['reopened_tuesday'], result['tuesday_handover'])
        bodies = {name: [item['body'] for item in entries] for name, entries in result['inboxes'].items()}
        self.assertEqual(bodies, {
            'A': ['[讲座]\n讲座\n周一讲座\n\n[展讯]\n展讯\n周一展讯', '[展讯]\n展讯\n周二展讯'],
            'B': ['[讲座]\n讲座\n周二讲座\n\n[展讯]\n展讯\n周二展讯'],
        })
