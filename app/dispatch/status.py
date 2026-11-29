from dataclasses import dataclass

from app.dispatch.handoff import StationUnavailable
from app.dispatch.registry import get_request, record_dispatch_outcome
from app.http_json import Problem


@dataclass(frozen=True)
class DispatchOutcome:
    status: str
    request: str
    edition: str
    reader: str
    envelope: dict | None = None

    def document(self):
        if self.envelope is not None:
            return self.envelope
        return {'status': self.status, 'request': self.request, 'edition': self.edition, 'reader': self.reader}


def _from_document(document):
    status = document['status']
    envelope = document if status == 'accepted' else None
    return DispatchOutcome(status, document['request'], document['edition'], document['reader'], envelope)


def pending(connection, request):
    document = DispatchOutcome('pending', **request.binding()).document()
    return _from_document(record_dispatch_outcome(connection, request.request, document))


def observe(connection, request, facts):
    status = facts.get('status')
    if status == 'unregistered' and facts.get('request') == request.request:
        return pending(connection, request)
    if any(facts.get(field) != value for field, value in request.binding().items()):
        raise Problem(502, 'station_binding_mismatch')
    if status == 'accepted':
        if (not isinstance(facts.get('receipt'), str) or not facts['receipt']
                or type(facts.get('sequence')) is not int or facts['sequence'] < 1
                or not isinstance(facts.get('sections'), list) or not facts['sections']
                or not isinstance(facts.get('body'), str) or not isinstance(facts.get('inbox'), str)):
            raise Problem(502, 'invalid_acceptance_evidence')
        result = facts
    elif status in ('ready', 'stale_draft', 'no_sections'):
        result = DispatchOutcome('no_sections' if status == 'no_sections' else 'pending', **request.binding()).document()
    else:
        raise Problem(502, 'unknown_station_outcome')
    return _from_document(record_dispatch_outcome(connection, request.request, result))


def receipt(connection, station, request_number):
    request = get_request(connection, request_number)
    try:
        facts = station.lookup_acceptance(request.request)
    except StationUnavailable:
        return pending(connection, request)
    return observe(connection, request, facts)
