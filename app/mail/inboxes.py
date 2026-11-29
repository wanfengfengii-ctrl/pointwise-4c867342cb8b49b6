from app.http_json import Problem, atomic
from app.mail.envelopes import find_letter_by_receipt, member_sections, members


SCHEMA = '''
CREATE TABLE IF NOT EXISTS inbox_entries (
    delivery_order INTEGER PRIMARY KEY,
    receipt TEXT NOT NULL UNIQUE REFERENCES letters(receipt),
    inbox TEXT NOT NULL REFERENCES readers(inbox)
);
CREATE TABLE IF NOT EXISTS inbox_claims (
    request TEXT PRIMARY KEY REFERENCES station_requests(request),
    delivery_order INTEGER NOT NULL REFERENCES inbox_entries(delivery_order)
);
CREATE TABLE IF NOT EXISTS inbox_fail_next (
    inbox TEXT PRIMARY KEY REFERENCES readers(inbox)
);
'''


def schedule_failure(connection, inbox):
    with atomic(connection):
        if not connection.execute('SELECT 1 FROM readers WHERE inbox = ?', (inbox,)).fetchone():
            raise Problem(404, 'inbox_not_found')
        connection.execute('INSERT INTO inbox_fail_next VALUES (?) ON CONFLICT(inbox) DO NOTHING', (inbox,))
        return {'inbox': inbox, 'status': 'failure_scheduled'}


def record_inbox_delivery(connection, letter):
    failure = connection.execute('DELETE FROM inbox_fail_next WHERE inbox = ?', (letter.inbox,))
    if failure.rowcount:
        return None
    cursor = connection.execute('INSERT INTO inbox_entries(receipt, inbox) VALUES (?, ?)',
                                (letter.receipt, letter.inbox))
    order = cursor.lastrowid
    for member in members(connection, letter.receipt):
        connection.execute('INSERT INTO inbox_claims VALUES (?, ?)', (member['request'], order))
    return order


def _entry(connection, delivery_order, letter):
    if letter.kind == 'bundle':
        return {'delivery_order': delivery_order, 'bundle': letter.bundle, 'receipt': letter.receipt,
                'reader': letter.reader, 'inbox': letter.inbox, 'body': letter.body,
                'members': members(connection, letter.receipt)}
    row = connection.execute('SELECT edition FROM station_requests WHERE request = ?',
                             (letter.request,)).fetchone()
    return {'delivery_order': delivery_order, 'receipt': letter.receipt, 'request': letter.request,
            'edition': row['edition'], 'reader': letter.reader, 'inbox': letter.inbox,
            'sections': member_sections(connection, letter.request), 'body': letter.body}


def read_inbox(connection, inbox):
    rows = connection.execute(
        'SELECT delivery_order, receipt FROM inbox_entries WHERE inbox = ? ORDER BY delivery_order',
        (inbox,)
    ).fetchall()
    entries = []
    for row in rows:
        letter = find_letter_by_receipt(connection, row['receipt'])
        entries.append(_entry(connection, row['delivery_order'], letter))
    return entries
