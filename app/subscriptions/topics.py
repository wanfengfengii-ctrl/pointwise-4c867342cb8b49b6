from app.edition.catalog import require_topic
from app.http_json import Problem
from app.subscriptions.readers import get_reader


SCHEMA = '''
CREATE TABLE IF NOT EXISTS topics (
    reader TEXT NOT NULL REFERENCES readers(reader),
    topic TEXT NOT NULL,
    active INTEGER NOT NULL CHECK (active IN (0, 1)),
    PRIMARY KEY (reader, topic)
);
'''


def subscribe(connection, reader, topic):
    get_reader(connection, reader)
    require_topic(topic)
    row = connection.execute('SELECT active FROM topics WHERE reader = ? AND topic = ?', (reader, topic)).fetchone()
    if row is not None and not row['active']:
        raise Problem(409, 'topic_withdrawn')
    connection.execute('INSERT INTO topics VALUES (?, ?, 1) ON CONFLICT(reader, topic) DO NOTHING', (reader, topic))
    return {'reader': reader, 'topic': topic, 'status': 'active'}


def active_topics(connection, reader):
    rows = connection.execute('SELECT topic FROM topics WHERE reader = ? AND active = 1', (reader,))
    return {row['topic'] for row in rows}


def deactivate_topic(connection, reader, topic):
    get_reader(connection, reader)
    require_topic(topic)
    connection.execute(
        '''INSERT INTO topics VALUES (?, ?, 0)
           ON CONFLICT(reader, topic) DO UPDATE SET active = 0''', (reader, topic)
    )
