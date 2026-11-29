import argparse
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from app.edition.catalog import read_frozen_snapshot
from app.http_json import DROP_REPLY, JsonHandler, LocalServer, Problem, array, atomic, initialize_database, text
from app.mail import acceptance, bundles, delivery, envelopes, inboxes
from app.mail.backlog import list_pending_deliveries
from app.subscriptions import readers, topics, withdrawals


@dataclass(frozen=True)
class StationHooks:
    before_accept: Callable[[dict], None] | None = None
    drop_after_commit: Callable[[str, dict], bool] | None = None
    before_delivery_lookup: Callable[[str], None] | None = None


class StationHandler(JsonHandler):
    def _after_commit(self, operation, result):
        hook = self.server.hooks.drop_after_commit
        if hook is not None and hook(operation, result):
            return DROP_REPLY
        return result

    def route(self, connection, method, path, data):
        match method, path:
            case 'POST', '/subscriptions':
                with atomic(connection):
                    reader = readers.register_reader(connection, text(data, 'reader'), text(data, 'inbox'))
                    return topics.subscribe(connection, reader.reader, text(data, 'topic'))
            case 'POST', '/withdrawals':
                with atomic(connection):
                    reader = readers.register_reader(connection, text(data, 'reader'), text(data, 'inbox'))
                    request = withdrawals.begin_withdrawal(connection, text(data, 'withdrawal'), reader.reader, text(data, 'topic'))
                    confirmed = withdrawals.confirm_withdrawal(connection, request).document()
                return self._after_commit('withdraw', confirmed)
            case 'POST', '/requests':
                return acceptance.prepare_request(connection, text(data, 'request'), read_frozen_snapshot(data),
                                                  text(data, 'reader'), text(data, 'inbox'))
            case 'GET', '/acceptances':
                return acceptance.lookup_request(connection, text(data, 'request'))
            case 'POST', '/acceptances':
                request = text(data, 'request')
                edition = text(data, 'edition')
                reader = text(data, 'reader')
                candidate = array(data, 'sections')
                hook = self.server.hooks.before_accept
                if hook is not None:
                    hook(data)
                accepted = acceptance.accept(connection, request, edition, reader, candidate)
                if accepted['status'] == 'accepted':
                    return self._after_commit('accept', accepted)
                return accepted
            case 'POST', '/bundles':
                bundle = text(data, 'bundle')
                accepted = bundles.register(connection, bundle, array(data, 'requests'))
                if accepted['status'] == 'accepted':
                    return self._after_commit('bundle', accepted)
                return accepted
            case 'GET', '/bundles':
                return bundles.facts(connection, text(data, 'bundle'))
            case 'GET', '/backlog':
                return {'items': [item.document() for item in list_pending_deliveries(connection)]}
            case 'GET', '/deliveries':
                receipt = text(data, 'receipt')
                hook = self.server.hooks.before_delivery_lookup
                if hook is not None:
                    hook(receipt)
                return delivery.get_delivery_result(connection, receipt)
            case 'POST', '/deliveries':
                return delivery.deliver(connection, text(data, 'receipt'))
            case 'POST', '/deliveries/round':
                return {'results': delivery.deliver_pending(connection)}
            case 'GET', '/inboxes':
                inbox = text(data, 'inbox')
                return {'inbox': inbox, 'entries': inboxes.read_inbox(connection, inbox)}
            case 'POST', '/inboxes/fail-next':
                return inboxes.schedule_failure(connection, text(data, 'inbox'))
            case _:
                raise Problem(404, 'route_not_found')


def initialize_station(database):
    initialize_database(database, readers.SCHEMA, topics.SCHEMA, withdrawals.SCHEMA, acceptance.SCHEMA,
                        envelopes.SCHEMA, inboxes.SCHEMA, delivery.SCHEMA)


def serve_station(database, port=0, *, hooks=None):
    initialize_station(database)
    server = LocalServer(port, StationHandler, database)
    server.hooks = hooks if hooks is not None else StationHooks()
    return server


def main():
    parser = argparse.ArgumentParser(description='社区通讯本地邮件站')
    parser.add_argument('--db', required=True, type=Path)
    parser.add_argument('--port', type=int, default=8091)
    args = parser.parse_args()
    with serve_station(args.db, args.port) as server:
        print(f'station http://127.0.0.1:{server.server_port}', flush=True)
        server.serve_forever()


if __name__ == '__main__':
    main()
