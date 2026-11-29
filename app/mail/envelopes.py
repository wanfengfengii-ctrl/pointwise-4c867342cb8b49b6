import json
from dataclasses import dataclass

from app.edition.catalog import render_body
from app.http_json import dump


SCHEMA = '''
CREATE TABLE IF NOT EXISTS letters (
    sequence INTEGER PRIMARY KEY,
    receipt TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL CHECK (kind IN ('single', 'bundle')),
    request TEXT UNIQUE,
    bundle TEXT UNIQUE,
    reader TEXT NOT NULL REFERENCES readers(reader),
    inbox TEXT NOT NULL REFERENCES readers(inbox),
    body TEXT NOT NULL,
    CHECK ((kind = 'single' AND request IS NOT NULL AND bundle IS NULL)
        OR (kind = 'bundle' AND bundle IS NOT NULL AND request IS NULL))
);
CREATE TABLE IF NOT EXISTS letter_members (
    request TEXT PRIMARY KEY REFERENCES station_requests(request),
    receipt TEXT NOT NULL REFERENCES letters(receipt),
    ordinal INTEGER NOT NULL,
    sections TEXT NOT NULL,
    UNIQUE (receipt, ordinal)
);
CREATE TABLE IF NOT EXISTS bundle_registrations (
    bundle TEXT PRIMARY KEY,
    requests TEXT NOT NULL,
    reader TEXT NOT NULL REFERENCES readers(reader)
);
'''


@dataclass(frozen=True)
class Letter:
    sequence: int
    receipt: str
    kind: str
    request: str | None
    bundle: str | None
    reader: str
    inbox: str
    body: str


def _letter(row):
    if row is None:
        return None
    return Letter(row['sequence'], row['receipt'], row['kind'], row['request'], row['bundle'],
                  row['reader'], row['inbox'], row['body'])


def next_sequence(connection):
    return connection.execute('SELECT COALESCE(MAX(sequence), 0) + 1 FROM letters').fetchone()[0]


def find_letter_by_receipt(connection, receipt):
    return _letter(connection.execute('SELECT * FROM letters WHERE receipt = ?', (receipt,)).fetchone())


def find_letter_by_bundle(connection, bundle):
    return _letter(connection.execute('SELECT * FROM letters WHERE bundle = ?', (bundle,)).fetchone())


def find_registration(connection, bundle):
    row = connection.execute('SELECT requests, reader FROM bundle_registrations WHERE bundle = ?',
                             (bundle,)).fetchone()
    return None if row is None else (json.loads(row['requests']), row['reader'])


def save_registration(connection, bundle, requests, reader):
    connection.execute('INSERT INTO bundle_registrations VALUES (?, ?, ?)',
                       (bundle, dump(requests), reader))


def find_letter_for_request(connection, request):
    return _letter(connection.execute(
        '''SELECT l.* FROM letter_members AS m JOIN letters AS l USING (receipt)
           WHERE m.request = ?''', (request,)
    ).fetchone())


def member_sections(connection, request):
    row = connection.execute('SELECT sections FROM letter_members WHERE request = ?', (request,)).fetchone()
    return None if row is None else json.loads(row['sections'])


def members(connection, receipt):
    rows = connection.execute(
        '''SELECT m.request, m.sections, s.edition, l.reader, l.inbox
           FROM letter_members AS m
           JOIN letters AS l USING (receipt)
           JOIN station_requests AS s ON s.request = m.request
           WHERE m.receipt = ? ORDER BY m.ordinal''', (receipt,)
    )
    result = []
    for row in rows:
        sections = json.loads(row['sections'])
        result.append({'request': row['request'], 'edition': row['edition'], 'reader': row['reader'],
                       'inbox': row['inbox'], 'sections': sections, 'body': render_body(sections)})
    return result


def member_document(connection, letter, request):
    row = connection.execute(
        '''SELECT s.edition, m.sections FROM letter_members AS m
           JOIN station_requests AS s ON s.request = m.request
           WHERE m.request = ?''', (request,)
    ).fetchone()
    sections = json.loads(row['sections'])
    return {'status': 'accepted', 'request': request, 'edition': row['edition'],
            'reader': letter.reader, 'inbox': letter.inbox, 'receipt': letter.receipt,
            'sequence': letter.sequence, 'sections': sections, 'body': render_body(sections),
            'bundle': letter.bundle}


def single_document(connection, letter):
    row = connection.execute('SELECT edition FROM station_requests WHERE request = ?',
                             (letter.request,)).fetchone()
    sections = member_sections(connection, letter.request)
    return {'status': 'accepted', 'sequence': letter.sequence, 'request': letter.request,
            'edition': row['edition'], 'reader': letter.reader, 'inbox': letter.inbox,
            'receipt': letter.receipt, 'sections': sections, 'body': letter.body}


def bundle_document(connection, letter, requests):
    included = members(connection, letter.receipt)
    for member in included:
        member.update({'status': 'accepted', 'receipt': letter.receipt, 'sequence': letter.sequence,
                       'bundle': letter.bundle})
    return {'status': 'accepted', 'bundle': letter.bundle, 'requests': requests,
            'receipt': letter.receipt, 'sequence': letter.sequence, 'reader': letter.reader,
            'inbox': letter.inbox, 'body': letter.body, 'members': included}

def save_single_acceptance(connection, request, reader, inbox, sections):
    sequence = next_sequence(connection)
    receipt = f'R-{sequence:06d}'
    body = render_body(sections)
    connection.execute('INSERT INTO letters VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                       (sequence, receipt, 'single', request, None, reader, inbox, body))
    connection.execute('INSERT INTO letter_members VALUES (?, ?, 0, ?)',
                       (request, receipt, dump(sections)))
    return find_letter_by_receipt(connection, receipt)


def save_bundle_acceptance(connection, bundle, assembled, reader, inbox):
    sequence = next_sequence(connection)
    receipt = f'B-{sequence:06d}'
    body = '\n\n'.join(render_body(member['sections']) for member in assembled)
    connection.execute('INSERT INTO letters VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                       (sequence, receipt, 'bundle', None, bundle, reader, inbox, body))
    for ordinal, member in enumerate(assembled):
        connection.execute('INSERT INTO letter_members VALUES (?, ?, ?, ?)',
                           (member['request'], receipt, ordinal, dump(member['sections'])))
    return find_letter_by_receipt(connection, receipt)
