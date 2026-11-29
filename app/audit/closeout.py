from app.audit.exceptions import UnresolvedItem, list_unresolved_items
from app.audit.history import find_handover_by_edition, save_handover
from app.audit.reconcile import reconcile_edition
from app.dispatch.registry import list_edition_requests
from app.edition.catalog import get_release
from app.http_json import atomic


def _pending(edition, reason, items):
    return {'edition': edition, 'status': 'pending_closeout', 'reason': reason,
            'unresolved': [item.document() for item in items]}


def closeout(connection, station, edition):
    released = get_release(connection, edition)
    saved = find_handover_by_edition(connection, edition)
    if saved is not None:
        return saved.document()
    requests = list_edition_requests(connection, edition)
    if not requests:
        return _pending(edition, 'no_requests', [])
    reconciled = reconcile_edition(connection, station, requests)
    unresolved = list_unresolved_items(reconciled)
    with atomic(connection):
        saved = find_handover_by_edition(connection, edition)
        if saved is not None:
            return saved.document()
        actual = list_edition_requests(connection, edition)
        positions = {entry.position for entry in requests}
        if [item.position for item in actual] != [item.position for item in requests]:
            new_items = [UnresolvedItem(item.request, item.reader, 'scope_changed')
                         for item in actual if item.position not in positions]
            return _pending(edition, 'scope_changed', unresolved + new_items)
        if unresolved:
            return _pending(edition, 'unresolved', unresolved)
        report = {'release': released.document(), 'items': [item.document() for item in reconciled]}
        return save_handover(connection, edition, report).document()
