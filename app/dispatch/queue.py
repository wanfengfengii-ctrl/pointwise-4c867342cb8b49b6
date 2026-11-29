from app.dispatch.compose import compose_for_reader, select_sections
from app.dispatch.handoff import StationUnavailable
from app.dispatch.registry import bind_request
from app.dispatch.status import observe, pending
from app.edition.catalog import get_release
from app.http_json import Problem
from app.subscriptions.readers import get_reader


def queue(connection, station, request_number, edition, reader):
    request = bind_request(connection, request_number, edition, reader)
    return resume_dispatch(connection, station, request)


def resume_dispatch(connection, station, request):
    try:
        facts = station.lookup_acceptance(request.request)
        if facts.get('status') == 'unregistered' and not (request.outcome and request.outcome['status'] == 'accepted'):
            facts = station.prepare(request, get_release(connection, request.edition), get_reader(connection, request.reader))
        outcome = observe(connection, request, facts)
        if facts['status'] != 'ready' or outcome.status == 'accepted':
            return outcome
        edition = get_release(connection, request.edition)
        draft = compose_for_reader(connection, edition, request.reader)
        eligible = facts.get('eligible')
        if not isinstance(eligible, list) or not eligible or any(not isinstance(item, str) for item in eligible):
            raise Problem(502, 'invalid_station_eligibility')
        if draft.topics != eligible:
            draft = select_sections(edition, request.reader, eligible)
            if draft.topics != eligible:
                raise Problem(502, 'invalid_station_eligibility')
        return observe(connection, request, station.submit(request, draft))
    except StationUnavailable:
        return pending(connection, request)
