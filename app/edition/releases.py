import json

from app.edition.catalog import ReleasedEdition, read_release_record, store_release
from app.edition.proofs import build_proof, normalize_selection
from app.http_json import Problem, atomic


def release(connection, edition, selection):
    selection = normalize_selection(selection)
    with atomic(connection):
        previous = read_release_record(connection, edition)
        if previous is not None:
            if json.loads(previous['selection']) != selection:
                raise Problem(409, 'edition_conflict')
            return ReleasedEdition(edition, json.loads(previous['sections']))
        proof = build_proof(connection, selection)
        snapshot = ReleasedEdition(edition, proof.sections)
        store_release(connection, snapshot, selection)
        return snapshot
