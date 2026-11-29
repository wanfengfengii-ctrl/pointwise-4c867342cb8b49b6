import json

from app.dispatch.compose import compose_for_reader
from app.edition.catalog import ReleasedEdition


def binding(connection, request):
    return connection.execute(
        'SELECT request, edition, reader FROM station_requests WHERE request = ?', (request,)
    ).fetchone()


def expected_draft(connection, row):
    stored = connection.execute(
        'SELECT sections FROM station_editions WHERE edition = ?', (row['edition'],)
    ).fetchone()
    edition = ReleasedEdition(row['edition'], json.loads(stored['sections']))
    return compose_for_reader(connection, edition, row['reader'])
