"""Step 20: the download, against a real web server on this machine that misbehaves on request."""

import errno
import hashlib
import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from karoptimus.runtime import assets as downloader
from karoptimus.runtime import room
from karoptimus.runtime.assets import Order, fetch, proof_of_version

DATA = bytes(range(256)) * 12_000       # 3 MB, three pieces
SUM = hashlib.sha256(DATA).hexdigest()


class Server:
    """Answers like a real one. `plan` holds what goes wrong, one word for each GET."""

    def __init__(self):
        self.data, self.plan, self.asked, self.heads = DATA, [], [], 0
        self.headers = {"ETag": '"abc"'}
        self.head_headers, self.head_status = {}, 200
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_):
                pass

            def do_HEAD(self):
                outer.heads += 1
                self.send_response(outer.head_status)
                for name, value in ({"Content-Length": str(len(outer.data)), "Accept-Ranges": "bytes"}
                                    | outer.headers | outer.head_headers).items():
                    self.send_header(name, value)
                self.end_headers()

            def do_GET(self):
                outer.answer(self)

        class Quiet(ThreadingHTTPServer):
            def handle_error(self, *_):
                pass        # the other side hung up, and that's what some of these tests are about
        self.web = Quiet(("127.0.0.1", 0), Handler)
        self.web.daemon_threads = True
        threading.Thread(target=self.web.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()

    @property
    def url(self):
        return f"http://127.0.0.1:{self.web.server_port}/model.gguf"

    def answer(self, to):
        self.asked.append({name: to.headers[name] for name in ("Range", "If-Range") if to.headers[name]})
        fault = self.plan.pop(0) if self.plan else "clean"
        if fault == "busy":
            to.send_response(503)
            to.send_header("Content-Length", "0")
            to.end_headers()
            return
        begin = 0
        wanted, proof = to.headers["Range"], to.headers["If-Range"]
        current = (self.headers.get("ETag"), self.headers.get("Last-Modified"))
        if wanted and fault != "whole" and (proof is None or proof in current):
            begin = int(wanted[6:-1])
        rest = self.data[begin:]
        told = begin + (1 if fault == "off by one" else 0)
        if fault == "flip":
            rest = rest[:100] + bytes([rest[100] ^ 1]) + rest[101:]
        to.send_response(206 if begin else 200)
        to.send_header("Content-Length", str(len(rest) + (5 if fault == "too long" else 0)))
        if begin:
            to.send_header("Content-Range", f"bytes {told}-{len(self.data) - 1}/{len(self.data)}")
        if fault == "packed":
            to.send_header("Content-Encoding", "gzip")
        for name, value in self.headers.items():
            to.send_header(name, value)
        to.end_headers()
        if fault == "cut":
            to.wfile.write(rest[:len(rest) // 2])
            to.wfile.flush()
            to.connection.shutdown(socket.SHUT_RDWR)
            to.close_connection = True
            return
        to.wfile.write(rest)


@pytest.fixture
def server():
    made = Server()
    yield made
    made.web.shutdown()
    made.web.server_close()


@pytest.fixture(autouse=True)
def plenty(monkeypatch):
    monkeypatch.setattr(room, "room", lambda _: room.Room(500, 1000, False, 10**6))


def get(server, tmp_path, **more):
    return fetch(Order(server.url, len(DATA), SUM), tmp_path / "model.gguf", wait=lambda _: None, **more)


def left(tmp_path):
    return sorted(path.name for path in tmp_path.iterdir())


def test_a_clean_download(server, tmp_path):
    seen = []
    done = get(server, tmp_path, say=lambda at, size: seen.append((at, size)))
    assert (done.status, done.received, done.resumed_at) == ("ok", len(DATA), ())
    assert done.path.read_bytes() == DATA and left(tmp_path) == ["model.gguf"]
    assert seen[-1] == (len(DATA), len(DATA)) and server.asked == [{}] and server.heads == 1


def test_a_cut_line_goes_on_at_the_same_byte(server, tmp_path):
    server.plan = ["cut"]
    done = get(server, tmp_path)
    assert done.status == "ok" and done.path.read_bytes() == DATA
    begin, = done.resumed_at
    assert 0 < begin <= len(DATA) // 2
    assert server.asked == [{}, {"Range": f"bytes={begin}-", "If-Range": '"abc"'}]
    assert done.received == len(DATA)           # not one byte twice


def test_the_next_start_of_the_program_goes_on_too(server, tmp_path):
    server.plan = ["cut"]
    first = get(server, tmp_path, tries=1)
    assert first.status == "interrupted" and first.path is None
    assert left(tmp_path) == ["model.gguf.meta.json", "model.gguf.part"]
    told = json.loads((tmp_path / "model.gguf.meta.json").read_text())
    assert told == {"url": server.url, "size": len(DATA), "sha256": SUM, "if_range": '"abc"'}
    second = get(server, tmp_path)
    assert second.status == "ok" and second.received == len(DATA) - first.received
    assert left(tmp_path) == ["model.gguf"]


def test_many_cuts(server, tmp_path):
    server.plan = ["cut", "busy", "cut", "cut"]
    done = get(server, tmp_path)
    assert done.status == "ok" and done.path.read_bytes() == DATA
    assert list(done.resumed_at) == sorted(done.resumed_at)


def test_a_weak_etag_is_no_proof_so_it_starts_again(server, tmp_path):
    server.headers, server.plan = {"ETag": 'W/"abc"', "Last-Modified": "Thu, 01 Jan 2026 00:00:00 GMT"}, ["cut"]
    done = get(server, tmp_path)
    assert done.status == "ok" and done.path.read_bytes() == DATA
    assert server.asked == [{}, {}] and done.resumed_at == ()


def test_a_date_is_enough_without_an_etag(server, tmp_path):
    server.headers, server.plan = {"Last-Modified": "Thu, 01 Jan 2026 00:00:00 GMT"}, ["cut"]
    assert get(server, tmp_path).status == "ok"
    assert server.asked[1]["If-Range"] == "Thu, 01 Jan 2026 00:00:00 GMT"


def test_the_whole_file_instead_of_a_part_starts_again(server, tmp_path):
    server.plan = ["cut", "whole"]
    done = get(server, tmp_path)
    assert done.status == "ok" and done.path.read_bytes() == DATA and "Range" in server.asked[1]


def test_a_file_that_changed_in_between_is_noticed(server, tmp_path):
    server.plan = ["cut"]
    get(server, tmp_path, tries=1)
    server.headers, server.data = {"ETag": '"new"'}, DATA[:-1] + b"x"
    done = get(server, tmp_path)
    assert (done.status, done.help_code) == ("corrupt", "KO-NIC-01") and left(tmp_path) == []


@pytest.mark.parametrize("plan", [["cut", "off by one"], ["flip"], ["cut", "flip"], ["too long"], ["packed"]])
def test_every_mismatch_deletes_both_files(server, tmp_path, plan):
    server.plan = plan
    done = get(server, tmp_path)
    assert (done.status, done.help_code, done.path) == ("corrupt", "KO-NIC-01", None)
    assert left(tmp_path) == []


@pytest.mark.parametrize("headers", [{"Content-Length": "17"}, {"X-Linked-Size": "17"},
                                     {"X-Linked-Size": str(len(DATA)), "X-Linked-ETag": f'"{"0" * 64}"'}])
def test_another_file_is_refused_before_the_first_byte(server, tmp_path, headers):
    server.head_headers = headers
    assert get(server, tmp_path).help_code == "KO-NIC-01"
    assert server.asked == [] and left(tmp_path) == []


def test_the_sum_in_the_first_answer_may_agree(server, tmp_path):
    server.head_headers = {"X-Linked-Size": str(len(DATA)), "X-Linked-ETag": f'"{SUM}"'}
    assert get(server, tmp_path).status == "ok"


def test_a_missing_file_is_not_asked_for_again(server, tmp_path):
    server.head_status = 404
    done = get(server, tmp_path)
    assert (done.status, done.help_code, server.heads) == ("refused", None, 1)


def test_without_room_nothing_is_asked(server, tmp_path, monkeypatch):
    monkeypatch.setattr(room, "room", lambda _: room.Room(2.0, 1000, False, 10**6))
    done = get(server, tmp_path)
    assert done.status == "no_room" and "GB" in done.detail and server.heads == 0


@pytest.mark.parametrize("usable, already, fine", [
    (17.0, 0, True), (16.99, 0, False), (12.0, 5, True), (11.9, 5, False)])
def test_room_for_half_as_much_again_and_two_gigabytes(monkeypatch, tmp_path, usable, already, fine):
    monkeypatch.setattr(room, "room", lambda _: room.Room(usable, 1000, False, 10**6))
    assert (room.enough_for(tmp_path, 10 * 10**9, already * 10**9) is None) == fine


def test_a_drive_that_fills_up_on_the_way_gets_its_room_back(server, tmp_path, monkeypatch):
    def say(at, _):
        if at > 1_500_000:
            raise OSError(errno.ENOSPC, "No space left on device")
    done = get(server, tmp_path, say=say)
    assert done.status == "no_room" and left(tmp_path) == []


def test_too_hot_to_start(server, tmp_path):
    assert get(server, tmp_path, too_hot=lambda: "the card is at its limit").status == "stopped"
    assert server.heads == 0


def test_a_stop_by_the_watchdog_goes_through_and_keeps_the_part(server, tmp_path):
    class Stop(Exception):
        pass
    calls = []

    def go_on():
        calls.append(1)
        if len(calls) == 3:
            raise Stop
    with pytest.raises(Stop):
        get(server, tmp_path, go_on=go_on)
    assert get(server, tmp_path).resumed_at


@pytest.mark.parametrize("url", ["http://example.org/x.gguf", "ftp://127.0.0.1/x", "file:///etc/hostname"])
def test_only_encrypted_addresses(tmp_path, url):
    assert fetch(Order(url, 1, SUM), tmp_path / "x").status == "refused"


@pytest.mark.parametrize("change", [{"url": "x"}, {"size": 1}, {"sha256": "0"}, {"if_range": None}, None])
def test_a_note_that_doesn_t_fit_means_from_the_beginning(server, tmp_path, change):
    server.plan = ["cut"]
    get(server, tmp_path, tries=1)
    note = tmp_path / "model.gguf.meta.json"
    note.write_text("{" if change is None else json.dumps(json.loads(note.read_text()) | change))
    done = get(server, tmp_path)
    assert done.status == "ok" and done.resumed_at == () and server.asked[-1] == {}


def test_a_part_that_is_complete_is_only_checked(server, tmp_path):
    server.plan = ["cut"]
    get(server, tmp_path, tries=1)
    (tmp_path / "model.gguf.part").write_bytes(DATA)
    done = get(server, tmp_path)
    assert (done.status, done.received) == ("ok", 0) and len(server.asked) == 1


@pytest.mark.parametrize("headers, proof", [
    ({"ETag": '"a"'}, '"a"'), ({"ETag": 'W/"a"'}, None), ({"ETag": "a"}, None), ({"ETag": '"a" "b"'}, None),
    ({"X-Linked-ETag": '"b"'}, '"b"'), ({"ETag": '"a"', "X-Linked-ETag": '"b"'}, '"a"'), ({}, None),
    ({"Last-Modified": "Thu, 01 Jan 2026 00:00:00 GMT", "Date": "Thu, 01 Jan 2026 00:00:01 GMT"},
     "Thu, 01 Jan 2026 00:00:00 GMT"),
    ({"Last-Modified": "Thu, 01 Jan 2026 00:00:00 GMT", "Date": "Thu, 01 Jan 2026 00:00:00 GMT"}, None),
    ({"Last-Modified": "yesterday", "Date": "Thu, 01 Jan 2026 00:00:01 GMT"}, None)])
def test_what_proves_that_a_file_is_the_same(headers, proof):
    assert proof_of_version(headers) == proof


def test_the_server_that_sends_the_bytes_is_the_one_that_proves_them():
    """Hugging Face names one ETag in its first answer (the SHA-256) and another where the bytes lie. If-Range goes
    to the second server, so only its own ETag can ever fit there."""
    first, last = {"X-Linked-ETag": f'"{SUM}"'}, {"ETag": '"where the bytes lie"'.replace(" ", "-")}
    assert proof_of_version(last) != proof_of_version(first)
    assert downloader.TRIES > 1
