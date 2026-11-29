import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Lock, Thread
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, Request, build_opener

from app.dispatch.console_http import serve_console
from app.mail.station_http import StationHooks, serve_station


class ApiError(Exception):
    def __init__(self, status, document):
        self.status = status
        self.document = document
        super().__init__(f'HTTP {status}: {document}')


class Pause:
    def __init__(self):
        self.entered = Event()
        self.release = Event()
        self.payload = None

    def hold(self, payload):
        self.payload = payload
        self.entered.set()
        if not self.release.wait(10):
            raise RuntimeError('test failed to release an HTTP request')

    def wait(self):
        if not self.entered.wait(4):
            raise AssertionError('HTTP request did not reach the pause')
        return self.payload


class Workday:
    def __init__(self):
        self.directory = TemporaryDirectory(prefix='community-mail-')
        self.path = Path(self.directory.name)
        self.console = None
        self.station = None
        self.station_port = 0
        self.accept_pauses = {}
        self.delivery_pauses = {}
        self.lost_replies = set()
        self.controls_lock = Lock()
        self.opener = build_opener(ProxyHandler({}))

    def __enter__(self):
        try:
            self.start_station()
            self.start_console()
        except BaseException:
            self.__exit__(None, None, None)
            raise
        return self

    def __exit__(self, *exc):
        try:
            self.stop_console()
            self.stop_station()
        finally:
            self.directory.cleanup()

    @staticmethod
    def _start(server):
        worker = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.02}, daemon=True)
        worker.start()
        return server, worker

    @staticmethod
    def _stop(service):
        if service is not None:
            server, worker = service
            server.shutdown()
            server.server_close()
            worker.join()

    def start_station(self):
        hooks = StationHooks(self._before_accept, self._drop_reply, self._before_delivery_lookup)
        server = serve_station(self.path / 'station.sqlite', self.station_port, hooks=hooks)
        self.station_port = server.server_port
        self.station = self._start(server)

    def start_console(self):
        self.console = self._start(serve_console(self.path / 'console.sqlite', f'http://127.0.0.1:{self.station_port}'))

    def stop_console(self):
        self._stop(self.console)
        self.console = None

    def stop_station(self):
        self._stop(self.station)
        self.station = None

    def reopen(self):
        self.stop_console()
        self.stop_station()
        self.start_station()
        self.start_console()

    def _before_accept(self, payload):
        with self.controls_lock:
            pause = self.accept_pauses.pop(payload['request'], None)
        if pause is not None:
            pause.hold(payload)

    def _before_delivery_lookup(self, receipt):
        with self.controls_lock:
            pause = self.delivery_pauses.pop(receipt, None)
        if pause is not None:
            pause.hold(receipt)

    def _drop_reply(self, operation, outcome):
        if operation == 'accept':
            number = outcome['request']
        elif operation == 'bundle':
            number = outcome['bundle']
        else:
            number = outcome['withdrawal']
        key = (operation, number)
        with self.controls_lock:
            if key not in self.lost_replies:
                return False
            self.lost_replies.remove(key)
            return True

    def lose_reply(self, operation, number):
        with self.controls_lock:
            self.lost_replies.add((operation, number))

    @contextmanager
    def paused_call(self, kind, number, call):
        controls = self.accept_pauses if kind == 'accept' else self.delivery_pauses
        pause = Pause()
        with self.controls_lock:
            controls[number] = pause
        with ThreadPoolExecutor(max_workers=1) as worker:
            result = worker.submit(call)
            try:
                yield pause.wait(), result
            finally:
                pause.release.set()
                with self.controls_lock:
                    controls.pop(number, None)

    def _request(self, service, path, body, query):
        server, _ = service
        url = f'http://127.0.0.1:{server.server_port}' + path
        if query:
            url += '?' + urlencode(query)
        data = None if body is None else json.dumps(body, ensure_ascii=False).encode('utf-8')
        request = Request(url, data=data, headers={'Content-Type': 'application/json'})
        try:
            with self.opener.open(request, timeout=12) as response:
                return json.load(response)
        except HTTPError as exc:
            with exc:
                document = json.load(exc)
            raise ApiError(exc.code, document) from exc

    def front(self, path, body=None, **query):
        return self._request(self.console, path, body, query)

    def mail(self, path, body=None, **query):
        return self._request(self.station, path, body, query)

    def add_article(self, article, topic, title, body):
        return self.front('/articles', {'article': article, 'topic': topic, 'title': title, 'body': body})

    def add_edition(self, edition, label):
        self.add_article(edition + '-talk', 'talk', '讲座', label + '讲座')
        self.add_article(edition + '-exhibit', 'exhibit', '展讯', label + '展讯')
        return self.front('/editions', {'edition': edition, 'selection': [
            {'topic': 'talk', 'articles': [{'article': edition + '-talk'}]},
            {'topic': 'exhibit', 'articles': [{'article': edition + '-exhibit'}]},
        ]})

    def add_reader(self, reader, *topics):
        self.front('/readers', {'reader': reader, 'inbox': reader + '-box'})
        for topic in topics:
            self.front('/subscriptions', {'reader': reader, 'topic': topic})

    def send(self, request, edition, reader):
        return self.front('/dispatches', {'request': request, 'edition': edition, 'reader': reader})

    def bundle(self, bundle, requests):
        return self.front('/bundles', {'bundle': bundle, 'requests': requests})

    def bundle_state(self, bundle):
        return self.front('/bundles', bundle=bundle)

    def withdraw(self, withdrawal, reader, topic):
        return self.front('/withdrawals', {'withdrawal': withdrawal, 'reader': reader, 'topic': topic})

    def accepted(self, request):
        return self.mail('/acceptances', request=request)

    def receipt(self, request):
        return self.front('/receipts', request=request)

    def inbox(self, reader):
        return self.mail('/inboxes', inbox=reader + '-box')['entries']


def section_topics(document):
    return [section['topic'] for section in document.get('sections', [])]


def scenario(case_id, inputs, expected, actual, downstream_expected, downstream_actual, code_paths, oracle):
    evidence = {'case_id': case_id, 'input': inputs, 'expected': expected, 'actual': actual,
                'downstream_expected': downstream_expected, 'downstream_actual': downstream_actual,
                'code_paths': code_paths, 'oracle': oracle}
    print('POINTWISE_SCENARIO ' + json.dumps(evidence, ensure_ascii=False, sort_keys=True), flush=True)
