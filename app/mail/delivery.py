from app.http_json import Problem, atomic
from app.mail.backlog import list_pending_deliveries
from app.mail.envelopes import find_letter_by_receipt, member_sections
from app.mail.inboxes import record_inbox_delivery


SCHEMA = '''
CREATE TABLE IF NOT EXISTS delivery_progress (
    receipt TEXT PRIMARY KEY REFERENCES letters(receipt),
    status TEXT NOT NULL CHECK (status IN ('retryable', 'delivered')),
    attempts INTEGER NOT NULL CHECK (attempts > 0),
    delivery_order INTEGER UNIQUE REFERENCES inbox_entries(delivery_order),
    CHECK ((status = 'delivered' AND delivery_order IS NOT NULL)
        OR (status = 'retryable' AND delivery_order IS NULL))
);
'''


def _require_letter(connection, receipt):
    letter = find_letter_by_receipt(connection, receipt)
    if letter is None:
        raise Problem(404, 'receipt_not_found')
    return letter


def _document(connection, letter):
    document = {'receipt': letter.receipt, 'sequence': letter.sequence, 'reader': letter.reader,
                'inbox': letter.inbox}
    if letter.kind == 'bundle':
        document['bundle'] = letter.bundle
    else:
        row = connection.execute('SELECT edition FROM station_requests WHERE request = ?',
                                 (letter.request,)).fetchone()
        document['request'] = letter.request
        document['edition'] = row['edition']
    return document


def _current_result(connection, letter):
    saved = connection.execute(
        'SELECT status, attempts, delivery_order FROM delivery_progress WHERE receipt = ?', (letter.receipt,)
    ).fetchone()
    base = _document(connection, letter)
    if saved is None:
        return {**base, 'status': 'pending_delivery', 'attempts': 0}
    if saved['status'] == 'retryable':
        return {**base, 'status': 'retryable', 'attempts': saved['attempts'],
                'reason': 'inbox_temporarily_unavailable'}
    return {**base, 'status': 'delivered', 'attempts': saved['attempts'],
            'delivery_order': saved['delivery_order']}


def get_delivery_result(connection, receipt):
    with atomic(connection, write=False):
        return _current_result(connection, _require_letter(connection, receipt))


def deliver(connection, receipt):
    with atomic(connection):
        letter = _require_letter(connection, receipt)
        current = _current_result(connection, letter)
        if current['status'] == 'delivered':
            return current
        order = record_inbox_delivery(connection, letter)
        status = 'retryable' if order is None else 'delivered'
        connection.execute(
            '''INSERT INTO delivery_progress VALUES (?, ?, ?, ?)
               ON CONFLICT(receipt) DO UPDATE SET status = excluded.status,
                   attempts = excluded.attempts, delivery_order = excluded.delivery_order''',
            (receipt, status, current['attempts'] + 1, order)
        )
        return _current_result(connection, letter)


def deliver_pending(connection):
    work = list_pending_deliveries(connection)
    return [deliver(connection, item.receipt) for item in work]
