import argparse
from dataclasses import asdict
from pathlib import Path

from app.audit import history
from app.audit.closeout import closeout
from app.dispatch import bundles, registry
from app.dispatch.handoff import MailStationClient, StationUnavailable
from app.dispatch.queue import queue
from app.dispatch.status import receipt
from app.edition import articles, catalog
from app.edition.proofs import build_proof, normalize_selection
from app.edition.releases import release
from app.http_json import JsonHandler, LocalServer, Problem, array, atomic, initialize_database, revision_number, text
from app.subscriptions import readers, topics, withdrawals


def _subscribe(connection, station, data):
    reader = readers.get_reader(connection, text(data, 'reader'))
    topic = catalog.require_topic(text(data, 'topic'))
    try:
        evidence = station.subscribe(reader, topic)
    except StationUnavailable as exc:
        raise Problem(503, 'station_unavailable') from exc
    if evidence != {'reader': reader.reader, 'topic': topic, 'status': 'active'}:
        raise Problem(502, 'subscription_evidence_mismatch')
    with atomic(connection):
        return topics.subscribe(connection, reader.reader, topic)


def _withdraw(connection, station, data):
    with atomic(connection):
        request = withdrawals.begin_withdrawal(connection, text(data, 'withdrawal'), text(data, 'reader'), text(data, 'topic'))
    if request.status == 'confirmed':
        return request.document()
    try:
        evidence = station.check_withdrawal(request, readers.get_reader(connection, request.reader))
    except StationUnavailable:
        return withdrawals.get_withdrawal(connection, request.withdrawal).document()
    if evidence != {**request.document(), 'status': 'confirmed'}:
        raise Problem(502, 'withdrawal_evidence_mismatch')
    with atomic(connection):
        return withdrawals.confirm_withdrawal(connection, request).document()


class ConsoleHandler(JsonHandler):
    def route(self, connection, method, path, data):
        station = self.server.station
        match method, path:
            case 'POST', '/articles':
                result = articles.register_article(connection, text(data, 'article'), text(data, 'topic'), text(data, 'title', 200), text(data, 'body', 8192))
                return asdict(result)
            case 'POST', '/articles/revisions':
                result = articles.revise_article(connection, text(data, 'article'), text(data, 'title', 200), text(data, 'body', 8192))
                return asdict(result)
            case 'GET', '/articles':
                query = dict(data)
                if 'revision' in data:
                    try:
                        query['revision'] = int(data['revision'])
                    except ValueError as exc:
                        raise Problem(400, 'invalid_revision') from exc
                return asdict(articles.read_article_revision(connection, text(data, 'article'), revision_number(query, optional=True)))
            case 'POST', '/proofs':
                selection = normalize_selection(array(data, 'selection'))
                with atomic(connection, write=False):
                    return build_proof(connection, selection).document()
            case 'POST', '/editions':
                return release(connection, text(data, 'edition'), array(data, 'selection')).document()
            case 'GET', '/editions':
                return catalog.get_release(connection, text(data, 'edition')).document()
            case 'POST', '/readers':
                with atomic(connection):
                    return asdict(readers.register_reader(connection, text(data, 'reader'), text(data, 'inbox')))
            case 'POST', '/subscriptions':
                return _subscribe(connection, station, data)
            case 'POST', '/withdrawals':
                return _withdraw(connection, station, data)
            case 'GET', '/withdrawals':
                result = withdrawals.get_withdrawal(connection, text(data, 'withdrawal'))
                if result is None:
                    raise Problem(404, 'withdrawal_not_found')
                return result.document()
            case 'POST', '/dispatches':
                return queue(connection, station, text(data, 'request'), text(data, 'edition'), text(data, 'reader')).document()
            case 'GET', '/receipts':
                return receipt(connection, station, text(data, 'request')).document()
            case 'POST', '/bundles':
                entry = bundles.bind_bundle(connection, text(data, 'bundle'), array(data, 'requests'))
                return bundles.process(connection, station, entry)
            case 'GET', '/bundles':
                return bundles.recheck(connection, station, text(data, 'bundle'))
            case 'POST', '/handovers':
                return closeout(connection, station, text(data, 'edition'))
            case 'GET', '/handovers':
                if 'number' in data and 'edition' not in data:
                    return history.find_handover_by_number(connection, text(data, 'number', 130)).document()
                if set(data) != {'edition'}:
                    raise Problem(400, 'specify_handover_key')
                result = history.find_handover_by_edition(connection, text(data, 'edition'))
                if result is None:
                    raise Problem(404, 'handover_not_found')
                return result.document()
            case _:
                raise Problem(404, 'route_not_found')


def initialize_console(database):
    initialize_database(database, catalog.SCHEMA, articles.SCHEMA, readers.SCHEMA, topics.SCHEMA,
                        withdrawals.SCHEMA, registry.SCHEMA, bundles.SCHEMA, history.SCHEMA)


def serve_console(database, station_url, port=0):
    station = MailStationClient(station_url)
    initialize_console(database)
    server = LocalServer(port, ConsoleHandler, database)
    server.station = station
    return server


def main():
    parser = argparse.ArgumentParser(description='社区活动通讯台')
    parser.add_argument('--db', required=True, type=Path)
    parser.add_argument('--station', default='http://127.0.0.1:8091')
    parser.add_argument('--port', type=int, default=8090)
    args = parser.parse_args()
    with serve_console(args.db, args.station, args.port) as server:
        print(f'console http://127.0.0.1:{server.server_port}', flush=True)
        server.serve_forever()


if __name__ == '__main__':
    main()
