import json
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from app.http_json import MAX_JSON, Problem, dump


class StationUnavailable(Exception):
    pass


class _NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class MailStationClient:
    def __init__(self, base_url, timeout=5):
        parsed = urlsplit(base_url)
        if (parsed.scheme != 'http' or parsed.hostname != '127.0.0.1' or parsed.port is None
                or parsed.username is not None or parsed.path not in ('', '/') or parsed.query or parsed.fragment):
            raise ValueError('station must be an HTTP URL at 127.0.0.1 with an explicit port')
        self.base_url = f'http://127.0.0.1:{parsed.port}'
        self.timeout = timeout
        self.opener = build_opener(ProxyHandler({}), _NoRedirects())

    def _request(self, path, *, query=None, payload=None):
        url = self.base_url + path
        if query is not None:
            url += '?' + urlencode(query)
        data = None if payload is None else dump(payload).encode('utf-8')
        request = Request(url, data=data, headers={'Content-Type': 'application/json'})
        try:
            try:
                response = self.opener.open(request, timeout=self.timeout)
            except HTTPError as exc:
                response = exc
            with response:
                status = response.getcode()
                raw = response.read(MAX_JSON + 1)
            if len(raw) > MAX_JSON:
                raise ValueError('oversize station response')
            document = json.loads(raw)
            if not isinstance(document, dict):
                raise ValueError('expected station response object')
        except (OSError, HTTPException, ValueError, RecursionError) as exc:
            raise StationUnavailable(path) from exc
        if status >= 500 or 300 <= status < 400:
            raise StationUnavailable(path)
        if status >= 400:
            raise Problem(status, document.get('error', 'station_rejected'))
        return document

    def subscribe(self, reader, topic):
        return self._request('/subscriptions', payload={'reader': reader.reader, 'inbox': reader.inbox, 'topic': topic})

    def check_withdrawal(self, withdrawal, reader):
        return self._request('/withdrawals', payload={
            'withdrawal': withdrawal.withdrawal, 'reader': reader.reader, 'inbox': reader.inbox,
            'topic': withdrawal.topic,
        })

    def prepare(self, request, release, reader):
        return self._request('/requests', payload={**request.binding(), 'sections': release.sections, 'inbox': reader.inbox})

    def submit(self, request, draft):
        return self._request('/acceptances', payload={**request.binding(), 'sections': draft.sections})

    def lookup_acceptance(self, request):
        return self._request('/acceptances', query={'request': request})

    def lookup_delivery(self, receipt):
        return self._request('/deliveries', query={'receipt': receipt})

    def prepare_bundle(self, bundle, requests):
        return self._request('/bundles', payload={'bundle': bundle, 'requests': requests})

    def lookup_bundle(self, bundle):
        return self._request('/bundles', query={'bundle': bundle})
