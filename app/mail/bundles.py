from app.http_json import Problem, atomic
from app.mail import acceptance, envelopes
from app.subscriptions.readers import get_reader


def _validate(requests):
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


def _rows(connection, requests):
    rows = []
    for request in requests:
        row = acceptance._binding(connection, request)
        if row is None:
            raise Problem(404, 'station_request_not_found')
        rows.append(row)
    return rows


def _check_shape(rows):
    if len({row['reader'] for row in rows}) != 1:
        raise Problem(400, 'bundle_readers_differ')
    editions = [row['edition'] for row in rows]
    if len(set(editions)) != len(editions):
        raise Problem(400, 'bundle_editions_repeat')


def _claimed_by_other(connection, request, bundle):
    letter = envelopes.find_letter_for_request(connection, request)
    return letter is not None and letter.bundle != bundle


def facts(connection, bundle):
    registration = envelopes.find_registration(connection, bundle)
    if registration is None:
        return {'status': 'unregistered', 'bundle': bundle}
    requests, reader = registration
    letter = envelopes.find_letter_by_bundle(connection, bundle)
    if letter is not None:
        return envelopes.bundle_document(connection, letter, requests)
    rows = _rows(connection, requests)
    _check_shape(rows)
    claims = [request for request in requests
              if _claimed_by_other(connection, request, bundle)]
    if claims:
        return {'bundle': bundle, 'requests': requests, 'status': 'conflict', 'conflicts': claims}
    empty = [request for request, row in zip(requests, rows)
             if not acceptance._expected_draft(connection, row).sections]
    if empty:
        return {'bundle': bundle, 'requests': requests, 'status': 'no_sections', 'empty_requests': empty}
    return {'bundle': bundle, 'requests': requests, 'status': 'pending'}


def register(connection, bundle, requests):
    requests = _validate(requests)
    with atomic(connection):
        registration = envelopes.find_registration(connection, bundle)
        if registration is not None:
            if registration[0] != requests:
                raise Problem(409, 'bundle_conflict')
        else:
            rows = _rows(connection, requests)
            _check_shape(rows)
            envelopes.save_registration(connection, bundle, requests, rows[0]['reader'])
        document = facts(connection, bundle)
        if document['status'] != 'pending':
            return document
        rows = _rows(connection, requests)
        assembled = [{'request': request,
                      'sections': acceptance._expected_draft(connection, row).sections}
                     for request, row in zip(requests, rows)]
        reader = rows[0]['reader']
        inbox = get_reader(connection, reader).inbox
        envelopes.save_bundle_acceptance(connection, bundle, assembled, reader, inbox)
        return facts(connection, bundle)
