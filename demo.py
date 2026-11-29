import json

from tests.support import Workday


def run_day():
    with Workday() as day:
        day.add_edition('monday', '周一')
        day.add_edition('tuesday', '周二')
        day.front('/articles/revisions', {'article': 'monday-talk', 'title': '修订讲座', 'body': '供下一刊使用'})
        day.add_reader('A', 'talk', 'exhibit')
        day.add_reader('B', 'talk', 'exhibit')
        day.lose_reply('accept', 'M-A')
        first = day.send('M-A', 'monday', 'A')
        original = day.accepted('M-A')
        with day.paused_call('accept', 'T-A', lambda: day.send('T-A', 'tuesday', 'A')) as (_, future):
            withdrawal = day.withdraw('W-A', 'A', 'talk')
        late = future.result()
        day.reopen()
        recovered = day.receipt('M-A')
        day.send('T-A', 'tuesday', 'A')
        day.send('T-B', 'tuesday', 'B')
        day.mail('/inboxes/fail-next', {'inbox': 'A-box'})
        day.mail('/deliveries', {'receipt': original['receipt']})
        blocked = day.front('/handovers', {'edition': 'monday'})
        day.mail('/deliveries/round', {})
        monday = day.front('/handovers', {'edition': 'monday'})
        tuesday = day.front('/handovers', {'edition': 'tuesday'})
        day.reopen()
        return {'withdrawal': withdrawal, 'initial_console_state': first['status'], 'late_console_state': late['status'],
                'monday_original': original, 'monday_recovered': recovered, 'pending_handover': blocked,
                'monday_handover': monday, 'tuesday_handover': tuesday,
                'reopened_tuesday': day.front('/handovers', number=tuesday['number']),
                'inboxes': {reader: day.inbox(reader) for reader in ('A', 'B')}}


if __name__ == '__main__':
    print(json.dumps(run_day(), ensure_ascii=False, indent=2))
