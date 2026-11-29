import json
from dataclasses import dataclass

from app.edition.catalog import get_release
from app.http_json import Problem, atomic, dump
from app.subscriptions.readers import get_reader


SCHEMA = '''
CREATE TABLE IF NOT EXISTS dispatch_requests (
    position INTEGER PRIMARY KEY,
    request TEXT NOT NULL UNIQUE,
    edition TEXT NOT NULL REFERENCES editions(edition),
    reader TEXT NOT NULL REFERENCES readers(reader),
    outcome TEXT
);
CREATE INDEX IF NOT EXISTS dispatch_edition_order ON dispatch_requests(edition, position);
'''


@dataclass(frozen=True)
class DispatchRequest:
    position: int
    request: str
    edition: str
    reader: str
    outcome: dict | None

    def binding(self):
        return {'request': self.request, 'edition': self.edition, 'reader': self.reader}


def _decode(row):
    if row is None:
        return None
    values = dict(row)
    if values['outcome'] is not None:
        values['outcome'] = json.loads(values['outcome'])
    return DispatchRequest(**values)


def get_request(connection, request):
    row = connection.execute('SELECT * FROM dispatch_requests WHERE request = ?', (request,)).fetchone()
    entry = _decode(row)
    if entry is None:
        raise Problem(404, 'dispatch_not_found')
    return entry


def bind_request(connection, request, edition, reader):
    with atomic(connection):
        existing = _decode(connection.execute('SELECT * FROM dispatch_requests WHERE request = ?', (request,)).fetchone())
        if existing is not None:
            if (existing.edition, existing.reader) != (edition, reader):
                raise Problem(409, 'dispatch_conflict')
            return existing
        get_release(connection, edition)
        get_reader(connection, reader)
        connection.execute('INSERT INTO dispatch_requests(request, edition, reader) VALUES (?, ?, ?)', (request, edition, reader))
        return get_request(connection, request)


def list_edition_requests(connection, edition):
    rows = connection.execute('SELECT * FROM dispatch_requests WHERE edition = ? ORDER BY position', (edition,))
    return [_decode(row) for row in rows]


def record_dispatch_outcome(connection, request, result):
    with atomic(connection):
        previous = get_request(connection, request).outcome
        if previous is not None and previous['status'] == 'accepted':
            if result['status'] == 'accepted' and previous != result:
                raise Problem(502, 'acceptance_evidence_conflict')
            return previous
        connection.execute('UPDATE dispatch_requests SET outcome = ? WHERE request = ?', (dump(result), request))
        return result
