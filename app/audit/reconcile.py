from dataclasses import dataclass

from app.dispatch.handoff import StationUnavailable
from app.dispatch.status import receipt
from app.http_json import Problem


@dataclass(frozen=True)
class ReconciledReader:
    request: str
    reader: str
    state: str
    dispatch: dict
    delivery: dict | None = None

    def document(self):
        result = {'request': self.request, 'reader': self.reader, 'state': self.state, 'dispatch': self.dispatch}
        if self.delivery is not None:
            result['delivery'] = self.delivery
        return result


def _delivery_matches(acceptance, delivery):
    return all(delivery.get(field) == acceptance[field]
               for field in ('receipt', 'request', 'edition', 'reader', 'inbox', 'sequence'))


def reconcile_edition(connection, station, requests):
    results = []
    for request in requests:
        outcome = receipt(connection, station, request.request)
        document = outcome.document()
        if outcome.status != 'accepted':
            state = 'no_sections' if outcome.status == 'no_sections' else 'acceptance_pending'
            results.append(ReconciledReader(request.request, request.reader, state, document))
            continue
        try:
            delivery = station.lookup_delivery(document['receipt'])
        except StationUnavailable:
            delivery = None
        except Problem as exc:
            if exc.code != 'receipt_not_found':
                raise
            delivery = None
        if (delivery is None or not _delivery_matches(document, delivery)
                or delivery.get('status') not in ('pending_delivery', 'retryable', 'delivered')):
            results.append(ReconciledReader(request.request, request.reader, 'delivery_unavailable', document))
            continue
        if delivery['status'] == 'delivered' and (type(delivery.get('delivery_order')) is not int or delivery['delivery_order'] < 1):
            results.append(ReconciledReader(request.request, request.reader, 'delivery_unavailable', document))
            continue
        results.append(ReconciledReader(request.request, request.reader, delivery['status'], document, delivery))
    return results
