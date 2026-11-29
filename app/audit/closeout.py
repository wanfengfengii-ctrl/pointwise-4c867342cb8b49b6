from app.audit.exceptions import UnresolvedItem, list_unresolved_items
from app.audit.history import find_handover_by_edition, save_handover
from app.audit.reconcile import reconcile_edition
from app.dispatch import bundles
from app.dispatch.registry import list_edition_requests
from app.edition.catalog import get_release
from app.http_json import atomic


def _pending(edition, reason, items):
    return {'edition': edition, 'status': 'pending_closeout', 'reason': reason,
            'unresolved': [item.document() for item in items]}


def _bundle_items(described, request_numbers, readers):
    """Unsettled bundle members among this edition's requests, as unresolved entries."""
    wanted = set(request_numbers)
    by_request = {}
    for item in described:
        if item['status'] in ('accepted', 'conflict', 'no_sections'):
            continue
        outcome = item['outcome']
        if outcome is not None and outcome.get('status') == 'accepted':
            continue
        for request in item['requests']:
            if request in wanted:
                by_request[request] = UnresolvedItem(request, readers[request], 'bundle_pending',
                                                     bundle=item['bundle'])
    return by_request


def closeout(connection, station, edition):
    released = get_release(connection, edition)
    saved = find_handover_by_edition(connection, edition)
    if saved is not None:
        return saved.document()
    requests = list_edition_requests(connection, edition)
    if not requests:
        return _pending(edition, 'no_requests', [])
    numbers = [request.request for request in requests]
    readers = {request.request: request.reader for request in requests}
    descriptors = bundles.snapshot(connection, station, numbers)
    reconciled = reconcile_edition(connection, station, requests)
    unresolved = list_unresolved_items(reconciled)
    pending_bundles = _bundle_items(descriptors, numbers, readers)
    merged = [pending_bundles.get(item.request, item) for item in unresolved]
    if pending_bundles:
        known = {entry.request for entry in unresolved}
        merged.extend(item for request, item in pending_bundles.items() if request not in known)
    with atomic(connection):
        saved = find_handover_by_edition(connection, edition)
        if saved is not None:
            return saved.document()
        actual = list_edition_requests(connection, edition)
        current_numbers = [request.request for request in actual]
        if current_numbers != numbers or bundles.changed(connection, descriptors, current_numbers):
            positions = set(numbers)
            new_items = [UnresolvedItem(request, item.reader, 'scope_changed')
                         for item, request in zip(actual, current_numbers) if request not in positions]
            return _pending(edition, 'scope_changed', merged + new_items)
        if merged:
            return _pending(edition, 'unresolved', merged)
        report = {'release': released.document(), 'items': [item.document() for item in reconciled]}
        return save_handover(connection, edition, report).document()
