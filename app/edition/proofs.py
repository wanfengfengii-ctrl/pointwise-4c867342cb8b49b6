from dataclasses import dataclass

from app.edition.articles import read_article_revision
from app.edition.catalog import check_snapshot_size, make_section, render_body, require_topic
from app.http_json import Problem, array, revision_number, text


@dataclass(frozen=True)
class EditionProof:
    sections: list

    def document(self):
        return {'sections': self.sections, 'body': render_body(self.sections)}


def normalize_selection(selection):
    topics = set()
    articles = set()
    normalized = []
    for group in selection:
        if not isinstance(group, dict):
            raise Problem(400, 'invalid_section')
        topic = require_topic(text(group, 'topic'))
        if topic in topics:
            raise Problem(400, 'duplicate_topic')
        topics.add(topic)
        names = []
        for choice in array(group, 'articles'):
            if not isinstance(choice, dict):
                raise Problem(400, 'invalid_article_selection')
            name = text(choice, 'article')
            if name in articles:
                raise Problem(400, 'duplicate_article')
            articles.add(name)
            revision = revision_number(choice, optional=True)
            names.append({'article': name, 'revision': revision})
        normalized.append({'topic': topic, 'articles': names})
    return normalized


def build_proof(connection, selection):
    if not any(group['articles'] for group in selection):
        raise Problem(400, 'empty_edition')
    sections = []
    for group in selection:
        topic = group['topic']
        if not group['articles']:
            raise Problem(400, 'empty_section')
        revisions = []
        for choice in group['articles']:
            revision = read_article_revision(connection, choice['article'], choice['revision'])
            if revision.topic != topic:
                raise Problem(400, 'article_topic_mismatch')
            revisions.append(revision)
        revisions.sort(key=lambda item: item.position)
        sections.append(make_section(topic, [revision.source() for revision in revisions]))
    check_snapshot_size(sections)
    return EditionProof(sections)
