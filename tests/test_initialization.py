import unittest

from app.dispatch.console_http import initialize_console
from app.mail.station_http import initialize_station
from tests.support import Workday


class InitializationTests(unittest.TestCase):
    def test_repeated_initialization_keeps_user_edits_and_commits(self):
        with Workday() as day:
            edition = day.add_edition('monday', '周一')
            revised = day.front('/articles/revisions', {'article': 'monday-talk', 'title': '夜间讲座', 'body': '用户修订'})
            day.add_reader('A', 'talk', 'exhibit')
            original = day.send('M-A', 'monday', 'A')
            withdrawal = day.withdraw('W-A', 'A', 'talk')
            delivery = day.mail('/deliveries', {'receipt': original['receipt']})
            handover = day.front('/handovers', {'edition': 'monday'})
            day.stop_console()
            self.assertEqual(day.mail('/deliveries', {'receipt': original['receipt']}), delivery)
            day.stop_station()
            for _ in range(2):
                initialize_console(day.path / 'console.sqlite')
                initialize_station(day.path / 'station.sqlite')
            day.start_station()
            day.start_console()
            self.assertEqual(day.front('/articles', article='monday-talk'), revised)
            self.assertEqual(day.front('/articles', article='monday-talk', revision=1)['body'], '周一讲座')
            self.assertEqual(day.front('/editions', edition='monday'), edition)
            self.assertEqual(day.front('/withdrawals', withdrawal='W-A'), withdrawal)
            self.assertEqual(day.receipt('M-A'), original)
            self.assertEqual(day.mail('/deliveries', receipt=original['receipt']), delivery)
            self.assertEqual(len(day.inbox('A')), 1)
            self.assertEqual(day.front('/handovers', number=handover['number']), handover)
            next_edition = day.add_edition('tuesday', '周二')
            self.assertEqual(day.send('T-A', 'tuesday', 'A')['sections'], next_edition['sections'][1:])
