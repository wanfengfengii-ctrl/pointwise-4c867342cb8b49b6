import json
from dataclasses import dataclass

from app.http_json import Problem, dump


SCHEMA = '''
CREATE TABLE IF NOT EXISTS handovers (
    number TEXT PRIMARY KEY,
    edition TEXT NOT NULL UNIQUE REFERENCES editions(edition),
    report TEXT NOT NULL
);
'''


@dataclass(frozen=True)
class Handover:
    number: str
    edition: str
    report: dict

    def document(self):
        return {**self.report, 'status': 'closed', 'edition': self.edition, 'number': self.number}


def _decode(row):
    if row is None:
        return None
    return Handover(row['number'], row['edition'], json.loads(row['report']))


def save_handover(connection, edition, report):
    number = 'H-' + edition
    connection.execute('INSERT INTO handovers VALUES (?, ?, ?)', (number, edition, dump(report)))
    return Handover(number, edition, report)


def find_handover_by_edition(connection, edition):
    return _decode(connection.execute('SELECT * FROM handovers WHERE edition = ?', (edition,)).fetchone())


def find_handover_by_number(connection, number):
    result = _decode(connection.execute('SELECT * FROM handovers WHERE number = ?', (number,)).fetchone())
    if result is None:
        raise Problem(404, 'handover_not_found')
    return result
