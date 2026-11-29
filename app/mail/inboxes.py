import json
from dataclasses import asdict, dataclass

from app.http_json import Problem, atomic


SCHEMA = '''
CREATE TABLE IF NOT EXISTS inbox_entries (
    delivery_order INTEGER PRIMARY KEY,
    receipt TEXT NOT NULL UNIQUE REFERENCES envelopes(receipt),
    inbox TEXT NOT NULL REFERENCES readers(inbox)
);
CREATE TABLE IF NOT EXISTS inbox_fail_next (
    inbox TEXT PRIMARY KEY REFERENCES readers(inbox)
);
'''


@dataclass(frozen=True)
class InboxEntry:
    delivery_order: int
    receipt: str
    request: str
    edition: str
    reader: str
    inbox: str
    sections: list
    body: str

    def document(self):
        return asdict(self)


def schedule_failure(connection, inbox):
    with atomic(connection):
        if not connection.execute('SELECT 1 FROM readers WHERE inbox = ?', (inbox,)).fetchone():
            raise Problem(404, 'inbox_not_found')
        connection.execute('INSERT INTO inbox_fail_next VALUES (?) ON CONFLICT(inbox) DO NOTHING', (inbox,))
        return {'inbox': inbox, 'status': 'failure_scheduled'}


def record_inbox_delivery(connection, envelope):
    failure = connection.execute('DELETE FROM inbox_fail_next WHERE inbox = ?', (envelope.inbox,))
    if failure.rowcount:
        return None
    result = connection.execute('INSERT INTO inbox_entries(receipt, inbox) VALUES (?, ?)', (envelope.receipt, envelope.inbox))
    return InboxEntry(result.lastrowid, envelope.receipt, envelope.request, envelope.edition,
                      envelope.reader, envelope.inbox, envelope.sections, envelope.body)


def read_inbox(connection, inbox):
    rows = connection.execute(
        '''SELECT i.delivery_order, i.receipt, e.request, e.edition, e.reader, i.inbox, e.sections, e.body
           FROM inbox_entries AS i JOIN envelopes AS e USING (receipt)
           WHERE i.inbox = ? ORDER BY i.delivery_order''', (inbox,)
    )
    entries = []
    for row in rows:
        values = dict(row)
        values['sections'] = json.loads(values['sections'])
        entries.append(InboxEntry(**values))
    return entries
