import json
from dataclasses import dataclass

from app.http_json import Problem, array, dump, revision_number, text


SECTION_NAMES = {'exhibit': '展讯', 'talk': '讲座'}
MAX_EDITION_BYTES = 512 * 1024

SCHEMA = '''
CREATE TABLE IF NOT EXISTS editions (
    edition TEXT PRIMARY KEY,
    selection TEXT NOT NULL,
    sections TEXT NOT NULL
);
'''


@dataclass(frozen=True)
class ReleasedEdition:
    edition: str
    sections: list

    def document(self):
        return {'edition': self.edition, 'sections': self.sections, 'body': render_body(self.sections)}


def require_topic(topic):
    if topic not in SECTION_NAMES:
        raise Problem(400, 'unknown_topic')
    return topic


def make_section(topic, articles):
    return {
        'topic': topic,
        'articles': articles,
        'body': '\n\n'.join(article['title'] + '\n' + article['body'] for article in articles),
    }


def render_body(sections):
    return '\n\n'.join('[' + SECTION_NAMES[section['topic']] + ']\n' + section['body'] for section in sections)


def read_release_record(connection, edition):
    return connection.execute('SELECT selection, sections FROM editions WHERE edition = ?', (edition,)).fetchone()


def get_release(connection, edition):
    row = read_release_record(connection, edition)
    if row is None:
        raise Problem(404, 'edition_not_found')
    return ReleasedEdition(edition, json.loads(row['sections']))


def store_release(connection, edition, selection):
    connection.execute(
        'INSERT INTO editions VALUES (?, ?, ?)', (edition.edition, dump(selection), dump(edition.sections))
    )


def check_snapshot_size(sections):
    if len(dump(sections).encode('utf-8')) > MAX_EDITION_BYTES:
        raise Problem(400, 'edition_too_large')


def read_frozen_snapshot(data):
    edition = text(data, 'edition')
    sections = array(data, 'sections')
    if not sections:
        raise Problem(400, 'empty_edition')
    topics = set()
    sources = set()
    for section in sections:
        if not isinstance(section, dict):
            raise Problem(400, 'invalid_section')
        topic = require_topic(text(section, 'topic'))
        articles = array(section, 'articles')
        if not articles or topic in topics:
            raise Problem(400, 'invalid_section')
        topics.add(topic)
        for article in articles:
            if not isinstance(article, dict):
                raise Problem(400, 'invalid_source')
            name = text(article, 'article')
            if name in sources or article.keys() != {'article', 'revision', 'title', 'body'}:
                raise Problem(400, 'invalid_source')
            sources.add(name)
            revision_number(article)
            text(article, 'title', 200)
            text(article, 'body', 8192)
        if section != make_section(topic, articles):
            raise Problem(400, 'invalid_section_content')
    check_snapshot_size(sections)
    return ReleasedEdition(edition, sections)
