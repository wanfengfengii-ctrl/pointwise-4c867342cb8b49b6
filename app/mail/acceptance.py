import json

from app.dispatch.compose import compose_for_reader
from app.edition.catalog import ReleasedEdition
from app.http_json import Problem, atomic, dump
from app.mail import bindings, envelopes
from app.subscriptions.readers import get_reader, register_reader


SCHEMA = '''
CREATE TABLE IF NOT EXISTS station_editions (
    edition TEXT PRIMARY KEY,
    sections TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS station_requests (
    request TEXT PRIMARY KEY,
    edition TEXT NOT NULL REFERENCES station_editions(edition),
    reader TEXT NOT NULL REFERENCES readers(reader)
);
'''


def _binding(connection, request):
    return bindings.binding(connection, request)


def _check_binding(binding, edition, reader):
    if (binding['edition'], binding['reader']) != (edition, reader):
        raise Problem(409, 'dispatch_conflict')


def _expected_draft(connection, binding):
    return bindings.expected_draft(connection, binding)


def _facts(connection, binding):
    letter = envelopes.find_letter_for_request(connection, binding['request'])
    if letter is not None:
        if letter.kind == 'bundle':
            return envelopes.member_document(connection, letter, binding['request'])
        return envelopes.single_document(connection, letter)
    draft = _expected_draft(connection, binding)
    return {**dict(binding), 'status': 'ready' if draft.sections else 'no_sections', 'eligible': draft.topics}


def prepare_request(connection, request, edition, reader, inbox):
    with atomic(connection):
        existing = _binding(connection, request)
        if existing is not None:
            _check_binding(existing, edition.edition, reader)
        register_reader(connection, reader, inbox)
        snapshot = dump(edition.sections)
        stored = connection.execute('SELECT sections FROM station_editions WHERE edition = ?', (edition.edition,)).fetchone()
        if stored is None:
            connection.execute('INSERT INTO station_editions VALUES (?, ?)', (edition.edition, snapshot))
        elif stored['sections'] != snapshot:
            raise Problem(409, 'station_edition_conflict')
        if existing is None:
            connection.execute('INSERT INTO station_requests VALUES (?, ?, ?)', (request, edition.edition, reader))
        return _facts(connection, _binding(connection, request))


def lookup_request(connection, request):
    with atomic(connection, write=False):
        binding = _binding(connection, request)
        if binding is None:
            return {'status': 'unregistered', 'request': request}
        return _facts(connection, binding)


def check_first_acceptance(connection, binding, candidate_sections):
    expected = _expected_draft(connection, binding)
    if not expected.sections:
        return 'no_sections', expected
    if dump(candidate_sections) != dump(expected.sections):
        return 'stale_draft', expected
    return 'accepted', expected


def accept(connection, request, edition, reader, candidate_sections):
    with atomic(connection):
        binding = _binding(connection, request)
        if binding is None:
            raise Problem(404, 'station_request_not_found')
        _check_binding(binding, edition, reader)
        previous = envelopes.find_letter_for_request(connection, request)
        if previous is not None:
            if previous.kind == 'bundle':
                return envelopes.member_document(connection, previous, request)
            return envelopes.single_document(connection, previous)
        status, expected = check_first_acceptance(connection, binding, candidate_sections)
        if status != 'accepted':
            return {**dict(binding), 'status': status, 'eligible': expected.topics}
        inbox = get_reader(connection, reader).inbox
        letter = envelopes.save_single_acceptance(connection, request, reader, inbox, expected.sections)
        return envelopes.single_document(connection, letter)
