import json
import sqlite3
from contextlib import closing, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit


MAX_JSON = 4 * 1024 * 1024
DROP_REPLY = object()


class Problem(Exception):
    def __init__(self, status, code):
        super().__init__(code)
        self.status = status
        self.code = code


def dump(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(',', ':'))


def text(data, name, limit=128):
    value = data.get(name)
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise Problem(400, 'invalid_' + name)
    try:
        value.encode('utf-8')
    except UnicodeEncodeError as exc:
        raise Problem(400, 'invalid_' + name) from exc
    return value


def array(data, name):
    value = data.get(name)
    if not isinstance(value, list):
        raise Problem(400, 'invalid_' + name)
    return value


def revision_number(data, *, optional=False):
    value = data.get('revision')
    if optional and 'revision' not in data:
        return None
    if type(value) is not int or not 0 < value <= 2**63 - 1:
        raise Problem(400, 'invalid_revision')
    return value


def open_database(path):
    connection = sqlite3.connect(path, timeout=5, isolation_level=None)
    connection.row_factory = sqlite3.Row
    connection.execute('PRAGMA foreign_keys = ON')
    return connection


@contextmanager
def atomic(connection, *, write=True):
    if connection.in_transaction:
        yield
        return
    connection.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
    with connection:
        yield


def initialize_database(path, *schemas):
    with closing(open_database(path)) as connection:
        connection.executescript('BEGIN IMMEDIATE;\n' + '\n'.join(schemas) + '\nCOMMIT;')


class LocalServer(ThreadingHTTPServer):
    allow_reuse_address = True

    def __init__(self, port, handler, database):
        self.database = database
        super().__init__(('127.0.0.1', port), handler)


def _reject_constant(value):
    raise ValueError(value)


class JsonHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        return

    def do_GET(self):
        self._handle('GET')

    def do_POST(self):
        self._handle('POST')

    def _read_object(self):
        try:
            length = int(self.headers.get('Content-Length', ''))
            if not 0 < length <= MAX_JSON:
                raise ValueError('length')
            data = json.loads(self.rfile.read(length), parse_constant=_reject_constant)
        except (ValueError, RecursionError) as exc:
            raise Problem(400, 'invalid_json') from exc
        if not isinstance(data, dict):
            raise Problem(400, 'expected_object')
        return data

    def _handle(self, method):
        self.close_connection = True
        try:
            target = urlsplit(self.path)
            if method == 'GET':
                values = parse_qs(target.query, keep_blank_values=True, max_num_fields=16)
                if any(len(items) != 1 for items in values.values()):
                    raise Problem(400, 'duplicate_query_field')
                data = {name: items[0] for name, items in values.items()}
            else:
                data = self._read_object()
        except ValueError:
            self._reply(400, {'error': 'invalid_target'})
            return
        except Problem as exc:
            self._reply(exc.status, {'error': exc.code})
            return
        try:
            with closing(open_database(self.server.database)) as connection:
                result = self.route(connection, method, target.path, data)
        except Problem as exc:
            self._reply(exc.status, {'error': exc.code})
            return
        if result is not DROP_REPLY:
            self._reply(200, result)

    def _reply(self, status, data):
        encoded = dump(data).encode('utf-8')
        try:
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)
        except (BrokenPipeError, ConnectionResetError):
            return
