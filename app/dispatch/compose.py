from dataclasses import dataclass

from app.edition.catalog import ReleasedEdition, render_body
from app.subscriptions.audience import eligible_topics_for


@dataclass(frozen=True)
class PersonalDraft:
    edition: str
    reader: str
    sections: list

    @property
    def topics(self):
        return [section['topic'] for section in self.sections]

    @property
    def body(self):
        return render_body(self.sections)


def select_sections(edition: ReleasedEdition, reader, topics):
    topics = set(topics)
    sections = [section for section in edition.sections if section['topic'] in topics]
    return PersonalDraft(edition.edition, reader, sections)


def compose_for_reader(connection, edition, reader):
    return select_sections(edition, reader, eligible_topics_for(connection, reader))
