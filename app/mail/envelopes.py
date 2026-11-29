import json
from dataclasses import asdict, dataclass

from app.edition.catalog import render_body
from app.http_json import dump


SCHEMA = '''
CREATE TABLE IF NOT EXISTS envelopes (
    sequence INTEGER PRIMARY KEY,
    request TEXT NOT NULL UNIQUE REFERENCES station_requests(request),
    edition TEXT NOT NULL REFERENCES station_editions(edition),
    reader TEXT NOT NULL REFERENCES readers(reader),
    inbox TEXT NOT NULL REFERENCES readers(inbox),
    receipt TEXT NOT NULL UNIQUE,
    sections TEXT NOT NULL,
    body TEXT NOT NULL
);
'''


@dataclass(frozen=True)
class AcceptedEnvelope:
    sequence: int
    request: str
    edition: str
    reader: str
    inbox: str
    receipt: str
    sections: list
    body: str

    def document(self):
        return {'status': 'accepted', **asdict(self)}

    def reference(self):
        return {'receipt': self.receipt, 'sequence': self.sequence, 'request': self.request,
                'edition': self.edition, 'reader': self.reader, 'inbox': self.inbox}


def _decode(row):
    if row is None:
        return None
    values = dict(row)
    values['sections'] = json.loads(values['sections'])
    return AcceptedEnvelope(**values)


def find_by_request(connection, request):
    return _decode(connection.execute('SELECT * FROM envelopes WHERE request = ?', (request,)).fetchone())


def find_by_receipt(connection, receipt):
    return _decode(connection.execute('SELECT * FROM envelopes WHERE receipt = ?', (receipt,)).fetchone())


def save_first_acceptance(connection, request, edition, reader, inbox, sections):
    sequence = connection.execute('SELECT COALESCE(MAX(sequence), 0) + 1 FROM envelopes').fetchone()[0]
    receipt = f'R-{sequence:06d}'
    body = render_body(sections)
    connection.execute('INSERT INTO envelopes VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                       (sequence, request, edition, reader, inbox, receipt, dump(sections), body))
    return AcceptedEnvelope(sequence, request, edition, reader, inbox, receipt, sections, body)
