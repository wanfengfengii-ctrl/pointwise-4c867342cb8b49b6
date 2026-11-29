import json
from contextlib import contextmanager
from threading import Event

from tests.support import Workday


class BundleFixture(Workday):
    def __init__(self):
        super().__init__()
        self._reply_drop = None

    def start_station(self):
        super().start_station()
        server, _ = self.station
        base_handler = server.RequestHandlerClass
        fixture = self

        class ReplyHandler(base_handler):
            def _reply(self, status, data):
                if not fixture._drop_matching_reply(self.command, self.path, status, data):
                    super()._reply(status, data)

        server.RequestHandlerClass = ReplyHandler

    @contextmanager
    def drop_station_reply(self, matches):
        dropped = Event()
        armed = (matches, dropped)
        with self.controls_lock:
            if self._reply_drop is not None:
                raise RuntimeError("a station reply drop is already armed")
            self._reply_drop = armed
        try:
            yield dropped
        finally:
            with self.controls_lock:
                if self._reply_drop is armed:
                    self._reply_drop = None

    def _drop_matching_reply(self, method, path, status, data):
        with self.controls_lock:
            if self._reply_drop is None:
                return False
            matches, dropped = self._reply_drop
            if not matches(method, path, status, data):
                return False
            self._reply_drop = None
            dropped.set()
            return True

    def register_sample(self):
        for edition, topic, label in (("monday", "talk", "周一讲座"), ("tuesday", "exhibit", "周二展讯")):
            source = edition + "-source"
            self.add_article(source, topic, label, label + "活动说明")
            self.front("/editions", {"edition": edition, "selection": [
                {"topic": topic, "articles": [{"article": source}]},
            ]})
        self.add_reader("A")
        return self.send("M", "monday", "A"), self.send("T", "tuesday", "A")


def is_m_first_acceptance(method, path, status, data):
    return (method == "POST" and path == "/acceptances" and status == 200
            and data.get("request") == "M" and data.get("status") == "accepted")


def main():
    with BundleFixture() as day:
        m, t = day.register_sample()
        assert m["status"] == t["status"] == "no_sections"
        for topic in ("talk", "exhibit"):
            day.front("/subscriptions", {"reader": "A", "topic": topic})
        with day.drop_station_reply(is_m_first_acceptance) as dropped:
            with day.paused_call("accept", "M", lambda: day.send("M", "monday", "A")) as (packet, later):
                assert packet["edition"] == "monday"
                assert day.accepted("M")["status"] == day.accepted("T")["status"] == "ready"
                assert day.mail("/backlog")["items"] == []
            assert later.result()["status"] == "pending"
            assert dropped.is_set()
        day.reopen()
        saved = day.receipt("M")
        assert saved == day.accepted("M")
        assert saved["status"] == "accepted" and day.accepted("T")["status"] == "ready"
        assert [item["receipt"] for item in day.mail("/backlog")["items"]] == [saved["receipt"]]
        sent = day.mail("/deliveries", {"receipt": saved["receipt"]})
        assert sent["status"] == "delivered"
        entries = day.inbox("A")
        assert [(item["receipt"], item["body"]) for item in entries] == [(saved["receipt"], saved["body"])]
        print(json.dumps({"recovered": saved, "delivery": sent, "inbox": entries}, ensure_ascii=False))


if __name__ == "__main__":
    main()
