from dataclasses import asdict, dataclass

from app.edition.catalog import require_topic
from app.http_json import Problem
from app.subscriptions.readers import get_reader
from app.subscriptions.topics import deactivate_topic


SCHEMA = '''
CREATE TABLE IF NOT EXISTS withdrawals (
    withdrawal TEXT PRIMARY KEY,
    reader TEXT NOT NULL REFERENCES readers(reader),
    topic TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending', 'confirmed'))
);
'''


@dataclass(frozen=True)
class Withdrawal:
    withdrawal: str
    reader: str
    topic: str
    status: str

    def document(self):
        return asdict(self)


def get_withdrawal(connection, withdrawal):
    row = connection.execute('SELECT * FROM withdrawals WHERE withdrawal = ?', (withdrawal,)).fetchone()
    return Withdrawal(**dict(row)) if row is not None else None


def begin_withdrawal(connection, withdrawal, reader, topic):
    existing = get_withdrawal(connection, withdrawal)
    if existing is not None:
        if (existing.reader, existing.topic) != (reader, topic):
            raise Problem(409, 'withdrawal_conflict')
        return existing
    get_reader(connection, reader)
    require_topic(topic)
    connection.execute('INSERT INTO withdrawals VALUES (?, ?, ?, ?)', (withdrawal, reader, topic, 'pending'))
    return Withdrawal(withdrawal, reader, topic, 'pending')


def confirm_withdrawal(connection, withdrawal):
    if withdrawal.status == 'confirmed':
        return withdrawal
    deactivate_topic(connection, withdrawal.reader, withdrawal.topic)
    connection.execute(
        "UPDATE withdrawals SET status = 'confirmed' WHERE withdrawal = ?", (withdrawal.withdrawal,)
    )
    return Withdrawal(withdrawal.withdrawal, withdrawal.reader, withdrawal.topic, 'confirmed')
