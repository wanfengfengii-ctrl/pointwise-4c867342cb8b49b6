from app.http_json import Problem, atomic
from app.mail.backlog import list_pending_deliveries
from app.mail.envelopes import find_by_receipt
from app.mail.inboxes import record_inbox_delivery


SCHEMA = '''
CREATE TABLE IF NOT EXISTS delivery_progress (
    receipt TEXT PRIMARY KEY REFERENCES envelopes(receipt),
    status TEXT NOT NULL CHECK (status IN ('retryable', 'delivered')),
    attempts INTEGER NOT NULL CHECK (attempts > 0),
    delivery_order INTEGER UNIQUE REFERENCES inbox_entries(delivery_order),
    CHECK ((status = 'delivered' AND delivery_order IS NOT NULL)
        OR (status = 'retryable' AND delivery_order IS NULL))
);
'''


def _require_envelope(connection, receipt):
    envelope = find_by_receipt(connection, receipt)
    if envelope is None:
        raise Problem(404, 'receipt_not_found')
    return envelope


def _current_result(connection, envelope):
    saved = connection.execute(
        'SELECT status, attempts, delivery_order FROM delivery_progress WHERE receipt = ?', (envelope.receipt,)
    ).fetchone()
    if saved is None:
        return {**envelope.reference(), 'status': 'pending_delivery', 'attempts': 0}
    if saved['status'] == 'retryable':
        return {**envelope.reference(), 'status': 'retryable', 'attempts': saved['attempts'],
                'reason': 'inbox_temporarily_unavailable'}
    return {**envelope.reference(), 'status': 'delivered', 'attempts': saved['attempts'],
            'delivery_order': saved['delivery_order']}


def get_delivery_result(connection, receipt):
    with atomic(connection, write=False):
        return _current_result(connection, _require_envelope(connection, receipt))


def deliver(connection, receipt):
    with atomic(connection):
        envelope = _require_envelope(connection, receipt)
        current = _current_result(connection, envelope)
        if current['status'] == 'delivered':
            return current
        entry = record_inbox_delivery(connection, envelope)
        status = 'retryable' if entry is None else 'delivered'
        order = None if entry is None else entry.delivery_order
        connection.execute(
            '''INSERT INTO delivery_progress VALUES (?, ?, ?, ?)
               ON CONFLICT(receipt) DO UPDATE SET status = excluded.status,
                   attempts = excluded.attempts, delivery_order = excluded.delivery_order''',
            (receipt, status, current['attempts'] + 1, order)
        )
        return _current_result(connection, envelope)


def deliver_pending(connection):
    work = list_pending_deliveries(connection)
    return [deliver(connection, item.receipt) for item in work]
