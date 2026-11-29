from dataclasses import dataclass

from app.http_json import Problem


SCHEMA = '''
CREATE TABLE IF NOT EXISTS readers (
    reader TEXT PRIMARY KEY,
    inbox TEXT NOT NULL UNIQUE
);
'''


@dataclass(frozen=True)
class Reader:
    reader: str
    inbox: str


def register_reader(connection, reader, inbox):
    existing = connection.execute('SELECT inbox FROM readers WHERE reader = ?', (reader,)).fetchone()
    if existing is not None:
        if existing['inbox'] != inbox:
            raise Problem(409, 'reader_conflict')
        return Reader(reader, inbox)
    if connection.execute('SELECT 1 FROM readers WHERE inbox = ?', (inbox,)).fetchone():
        raise Problem(409, 'inbox_in_use')
    connection.execute('INSERT INTO readers VALUES (?, ?)', (reader, inbox))
    return Reader(reader, inbox)


def get_reader(connection, reader):
    row = connection.execute('SELECT reader, inbox FROM readers WHERE reader = ?', (reader,)).fetchone()
    if row is None:
        raise Problem(404, 'reader_not_found')
    return Reader(**dict(row))
