import json
from dataclasses import dataclass

from app.audit.history import find_handover_by_edition
from app.dispatch.handoff import StationUnavailable
from app.dispatch.registry import get_request
from app.http_json import Problem, atomic, dump


SCHEMA = '''
CREATE TABLE IF NOT EXISTS dispatch_bundles (
    position INTEGER PRIMARY KEY,
    bundle TEXT NOT NULL UNIQUE,
    requests TEXT NOT NULL,
    outcome TEXT
);
'''


@dataclass(frozen=True)
class BundleEntry:
    position: int
    bundle: str
    requests: list
    outcome: dict | None

    def pending_document(self):
        return {'bundle': self.bundle, 'requests': self.requests, 'status': 'pending'}


def _decode(row):
    if row is None:
        return None
    values = dict(row)
    values['requests'] = json.loads(values['requests'])
    if values['outcome'] is not None:
        values['outcome'] = json.loads(values['outcome'])
    return BundleEntry(**values)


def get_bundle(connection, bundle):
    entry = _decode(connection.execute('SELECT * FROM dispatch_bundles WHERE bundle = ?', (bundle,)).fetchone())
    if entry is None:
        raise Problem(404, 'bundle_not_found')
    return entry


def _validate_requests(requests):
    if not isinstance(requests, list) or len(requests) < 2:
        raise Problem(400, 'invalid_requests')
    normalised = []
    for item in requests:
        if not isinstance(item, str) or not item.strip() or len(item) > 128:
            raise Problem(400, 'invalid_requests')
        try:
            item.encode('utf-8')
        except UnicodeEncodeError as exc:
            raise Problem(400, 'invalid_requests') from exc
        normalised.append(item)
    if len(set(normalised)) != len(normalised):
        raise Problem(400, 'invalid_requests')
    return normalised


def bind_bundle(connection, bundle, requests):
    requests = _validate_requests(requests)
    with atomic(connection):
        existing = _decode(connection.execute('SELECT * FROM dispatch_bundles WHERE bundle = ?', (bundle,)).fetchone())
        if existing is not None:
            if existing.requests != requests:
                raise Problem(409, 'bundle_conflict')
            return existing
        members = [get_request(connection, request) for request in requests]
        if len({member.reader for member in members}) != 1:
            raise Problem(400, 'bundle_readers_differ')
        editions = [member.edition for member in members]
        if len(set(editions)) != len(editions):
            raise Problem(400, 'bundle_editions_repeat')
        for edition in editions:
            if find_handover_by_edition(connection, edition) is not None:
                raise Problem(409, 'edition_closed')
        connection.execute('INSERT INTO dispatch_bundles(bundle, requests) VALUES (?, ?)',
                           (bundle, dump(requests)))
        return get_bundle(connection, bundle)


def touching(connection, request_numbers):
    numbers = set(request_numbers)
    entries = []
    for row in connection.execute('SELECT * FROM dispatch_bundles ORDER BY position'):
        entry = _decode(row)
        if numbers.intersection(entry.requests):
            entries.append(entry)
    return entries


def _validated(entry, document):
    if not isinstance(document, dict):
        raise Problem(502, 'invalid_bundle_evidence')
    status = document.get('status')
    if status not in ('accepted', 'pending', 'conflict', 'no_sections', 'unregistered'):
        raise Problem(502, 'unknown_station_outcome')
    if status == 'unregistered':
        return document
    if document.get('bundle') != entry.bundle or document.get('requests') != entry.requests:
        raise Problem(502, 'invalid_bundle_evidence')
    if status != 'accepted':
        return document
    members = document.get('members')
    receipt = document.get('receipt')
    sequence = document.get('sequence')
    if (not isinstance(members, list) or len(members) != len(entry.requests)
            or not isinstance(receipt, str) or not receipt
            or type(sequence) is not int or sequence < 1
            or not isinstance(document.get('body'), str)
            or not isinstance(document.get('reader'), str) or not isinstance(document.get('inbox'), str)):
        raise Problem(502, 'invalid_bundle_evidence')
    for member, request in zip(members, entry.requests):
        if (not isinstance(member, dict) or member.get('request') != request
                or member.get('bundle') != entry.bundle or member.get('receipt') != receipt
                or type(member.get('sequence')) is not int or member['sequence'] != sequence
                or not isinstance(member.get('edition'), str)
                or not isinstance(member.get('sections'), list) or not member['sections']
                or not isinstance(member.get('body'), str)):
            raise Problem(502, 'invalid_bundle_evidence')
    return document


def _record(connection, bundle, document):
    connection.execute('UPDATE dispatch_bundles SET outcome = ? WHERE bundle = ?', (dump(document), bundle))
    return document


def process(connection, station, entry):
    try:
        document = station.lookup_bundle(entry.bundle)
        if document.get('status') in ('unregistered', 'pending'):
            document = station.prepare_bundle(entry.bundle, entry.requests)
    except StationUnavailable:
        if entry.outcome is not None and entry.outcome.get('status') == 'accepted':
            return entry.outcome
        return entry.pending_document()
    document = _validated(entry, document)
    with atomic(connection):
        current = get_bundle(connection, entry.bundle)
        if current.outcome is not None and current.outcome.get('status') == 'accepted':
            return current.outcome
        return _record(connection, entry.bundle, document)


def _reader_of(connection, entry):
    return get_request(connection, entry.requests[0]).reader


def observe(connection, station, entry):
    """Read-only view of a bundle for closeout; never prepares a new station request."""
    reader = _reader_of(connection, entry)
    try:
        document = station.lookup_bundle(entry.bundle)
    except StationUnavailable:
        return {'bundle': entry.bundle, 'requests': entry.requests, 'reader': reader,
                'status': 'unavailable', 'outcome': entry.outcome}
    if document.get('status') == 'unregistered':
        return {'bundle': entry.bundle, 'requests': entry.requests, 'reader': reader,
                'status': 'pending', 'outcome': entry.outcome}
    document = _validated(entry, document)
    with atomic(connection):
        current = get_bundle(connection, entry.bundle)
        if current.outcome is not None and current.outcome.get('status') == 'accepted':
            document = current.outcome
        else:
            _record(connection, entry.bundle, document)
    return {'bundle': entry.bundle, 'requests': entry.requests, 'reader': reader,
            'status': document['status'], 'outcome': document}


def resume(connection, station, bundle):
    """POST /bundles: re-attempt preparation and recording for the original parameters."""
    return process(connection, station, get_bundle(connection, bundle))


def recheck(connection, station, bundle):
    """GET /bundles: read the current state without preparing a new station request."""
    entry = get_bundle(connection, bundle)
    if entry.outcome is not None and entry.outcome.get('status') == 'accepted':
        return entry.outcome
    try:
        document = station.lookup_bundle(entry.bundle)
    except StationUnavailable:
        return entry.outcome if entry.outcome is not None else entry.pending_document()
    if document.get('status') == 'unregistered':
        return entry.outcome if entry.outcome is not None else entry.pending_document()
    document = _validated(entry, document)
    with atomic(connection):
        current = get_bundle(connection, entry.bundle)
        if current.outcome is not None and current.outcome.get('status') == 'accepted':
            return current.outcome
        return _record(connection, entry.bundle, document)


def snapshot(connection, station, request_numbers):
    """Resolve every bundle touching the given requests, outside any write transaction."""
    return [observe(connection, station, entry) for entry in touching(connection, request_numbers)]


def changed(connection, expected, request_numbers):
    """True when a bundle touching these requests appeared or changed since the snapshot."""
    seen = {(item['bundle'], dump(item['outcome']) if item['outcome'] else None) for item in expected}
    current = {(entry.bundle, dump(entry.outcome) if entry.outcome is not None else None)
               for entry in touching(connection, request_numbers)}
    return current != seen