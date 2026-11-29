from dataclasses import dataclass

from app.edition.catalog import require_topic
from app.http_json import Problem, atomic


SCHEMA = '''
CREATE TABLE IF NOT EXISTS articles (
    position INTEGER PRIMARY KEY,
    article TEXT NOT NULL UNIQUE,
    topic TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS article_revisions (
    article TEXT NOT NULL REFERENCES articles(article),
    revision INTEGER NOT NULL,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    PRIMARY KEY (article, revision)
);
'''


@dataclass(frozen=True)
class ArticleRevision:
    article: str
    topic: str
    position: int
    revision: int
    title: str
    body: str

    def source(self):
        return {'article': self.article, 'revision': self.revision, 'title': self.title, 'body': self.body}


def register_article(connection, article, topic, title, body):
    require_topic(topic)
    with atomic(connection):
        if connection.execute('SELECT 1 FROM articles WHERE article = ?', (article,)).fetchone():
            raise Problem(409, 'article_exists')
        connection.execute('INSERT INTO articles(article, topic) VALUES (?, ?)', (article, topic))
        connection.execute(
            'INSERT INTO article_revisions VALUES (?, 1, ?, ?)', (article, title, body)
        )
        return read_article_revision(connection, article, 1)


def revise_article(connection, article, title, body):
    with atomic(connection):
        previous = read_article_revision(connection, article)
        revision = previous.revision + 1
        connection.execute('INSERT INTO article_revisions VALUES (?, ?, ?, ?)', (article, revision, title, body))
        return read_article_revision(connection, article, revision)


def read_article_revision(connection, article, revision=None):
    row = connection.execute(
        '''SELECT a.article, a.topic, a.position, r.revision, r.title, r.body
           FROM articles AS a JOIN article_revisions AS r USING (article)
           WHERE a.article = ? AND (? IS NULL OR r.revision = ?)
           ORDER BY r.revision DESC LIMIT 1''', (article, revision, revision)
    ).fetchone()
    if row is None:
        raise Problem(404, 'article_revision_not_found')
    return ArticleRevision(**dict(row))
