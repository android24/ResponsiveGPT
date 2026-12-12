"""No external sockets: run the actual SDK, HTTP/1.1 serializer and request ledger."""
from contextlib import contextmanager
import json
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
from threading import Event
from unittest import TestCase
from unittest.mock import Mock, patch

import httpcore
from openai import APIStatusError

from scripts import g6_presend_transport as candidate
from responsivegpt.infrastructure.request_ledger import RequestLedger, RequestUnresolved

HOST = "api.highwayapi.ai"
ADDR = [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("127.0.0.1", 443))]


class Wire:
    def __init__(self, faults, keepalive=False):
        self.faults = iter(faults)
        self.keepalive = keepalive
        self.sockets, self.connects, self.posts = [], [], []
        self.clock = 100.
        self.body_writes = 0

    def socket(self, *_):
        sock = Mock()
        self.sockets.append(sock)
        fault = next(self.faults)
        def connect(address):
            self.connects.append((address, sock.settimeout.call_args.args[0]))
            if fault == "timeout":
                self.clock += self.connects[-1][1]
                raise TimeoutError()
            if fault == "refused":
                raise ConnectionRefusedError()
        sock.connect.side_effect = connect
        def send(data):
            data = bytes(data)
            if data.startswith(b"POST "):
                self.posts.append(data.split(b"\r\n", 1)[0])
                if fault == "partial_write":
                    raise BrokenPipeError("unknown number of bytes sent")
            elif data:
                self.body_writes += 1
            return len(data)
        sock.send.side_effect = send
        body = json.dumps({"id":"fixture", "object":"chat.completion","created":1,"model":"gpt-5.2",
            "choices":[{"index":0,"finish_reason":"stop","message":{"role":"assistant","content":'{"ok":true}'}}],
            "usage":{"prompt_tokens":5,"completion_tokens":3,"total_tokens":8}}).encode()
        status = fault if isinstance(fault, int) else 200
        connection = "keep-alive" if self.keepalive else "close"
        reply = f"HTTP/1.1 {status} Fixture\r\nConnection: {connection}\r\nContent-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n".encode()+body
        sock.recv.side_effect = (ConnectionResetError() if fault == "partial_write" else
                                 TimeoutError() if fault == "lost_response" else [reply, b""])
        return sock


@contextmanager
def fixture(faults, tls_failure=False, keepalive=False):
    wire = Wire(faults, keepalive)
    guard = Mock()
    guard.deadline = {"deadline_wall_s": 105.}
    with TemporaryDirectory() as tmp:
        ledger = RequestLedger(Path(tmp)/"requests.sqlite",run_id="fixture",identity_hash="fixture",fault=guard)
        model = candidate.PreSendCandidateModel(api_key="synthetic",base_url=candidate.G6_BASE_URL,
            primary_model="gpt-5.2",fallback_model=None,max_retries=0,timeout_s=45,
            request_ledger=ledger,cache_enabled=False,cache_dir=tmp)
        try:
            model.set_request_scope(event_index=1,frame_index=10)
            model.backend.clock = lambda: wire.clock
            model.backend.resolve = Mock(return_value=ADDR)
            model.backend.socket_factory = wire.socket
            def tls(stream, ssl_context, server_hostname, timeout):
                assert ssl_context.check_hostname and server_hostname == HOST
                if tls_failure:
                    stream.close()
                    raise httpcore.ConnectTimeout("TLS handshake timeout")
                return stream
            with patch.object(candidate.SyncStream,"start_tls",tls), model.usage_context("reactive"):
                yield wire, ledger, model
        finally:
            model.client.close()
            ledger.close()


class SDKBoundaryTests(TestCase):
    def check_counts(self, ledger, state):
        row, = ledger.rows()
        self.assertEqual(row["state"],state)
        events = [r[0] for r in ledger.db.execute("select state from events order by seq")]
        self.assertEqual(events.count("prepared"),1)
        self.assertEqual(events.count("dispatch_started"),1)
        if state == "unknown":
            self.assertIsNone(row["response"])
            self.assertGreater(ledger.summary()["reserved_tokens"],0)
        return row["attempt_id"]

    def test_timeout_recovers_one_post_one_reservation(self):
        with fixture(["timeout", "ok"]) as (wire,ledger,model):
            self.assertEqual(model.complete_json("fixture","public"),{"ok":True})
            aid = self.check_counts(ledger,"parsed")
            self.assertEqual(wire.posts,[b"POST /openai/chat/completions HTTP/1.1"])
            self.assertEqual(wire.body_writes,1)
            self.assertEqual(wire.connects,[(("127.0.0.1",443),2.5)]*2)
            wire.sockets[0].close.assert_called_once()
            model.backend.resolve.assert_called_once()
            self.assertEqual(ledger.summary()["known_tokens"],8)
            rows = [json.loads(line) for line in (ledger.path.parent/"g6-presend-dials.jsonl").read_text().splitlines()]
            self.assertEqual({r["attempt_id"] for r in rows},{aid})
            self.assertEqual([(r["dial"],r["event"]) for r in rows],
                [(0,"resolve_started"),(0,"resolve_completed"),(1,"dial_started"),
                 (1,"tcp_timeout_before_stream"),(2,"dial_started"),(2,"tcp_connected")])

    def test_first_dial_succeeds_without_recovery(self):
        with fixture(["ok"]) as (w,l,m):
            self.assertEqual(m.complete_json("fixture","public"),{"ok":True})
            self.check_counts(l,"parsed")
            self.assertEqual((len(w.connects),len(w.posts)),(1,1))

    def test_second_timeout_no_post_no_resume(self):
        with fixture(["timeout","timeout"]) as (w,l,m):
            with self.assertRaises(RequestUnresolved):
                m.complete_json("fixture","public")
            self.check_counts(l,"unknown")
            l.recover()
            with self.assertRaises(RequestUnresolved):
                m.complete_json("fixture","public")
            self.check_counts(l,"unknown")
            self.assertEqual((len(w.connects),len(w.posts),w.clock),(2,0,105))

    def test_response_loss_on_reused_connection_is_not_a_dial_failure(self):
        orig = candidate.SyncStream.get_extra_info
        def extra(stream, key):
            return False if key == "is_readable" else orig(stream,key)
        with patch.object(candidate.SyncStream,"get_extra_info",extra),fixture(["ok"],keepalive=True) as (w,l,m):
            self.assertEqual(m.complete_json("fixture","first"),{"ok":True})
            w.sockets[0].recv.side_effect = TimeoutError()
            m.set_request_scope(event_index=1,frame_index=11)
            with self.assertRaises(RequestUnresolved):
                m.complete_json("fixture","second")
            self.assertEqual((len(w.connects),len(w.posts)),(1,2))
            self.assertEqual([r["state"] for r in l.rows()],["parsed","unknown"])

    def test_timeout_outside_connect_is_not_eligible(self):
        with fixture(["ok"]) as (w,l,m):
            def new(*args):
                sock = w.socket(*args)
                sock.settimeout.side_effect = TimeoutError("unclassified setup failure")
                return sock
            m.backend.socket_factory = new
            with self.assertRaises(RequestUnresolved):
                m.complete_json("fixture","public")
            self.check_counts(l,"unknown")
            self.assertEqual((len(w.sockets),len(w.connects),len(w.posts)),(1,0,0))

    def test_ambiguous_or_later_errors_never_replay(self):
        for faults,tls,posts in [(["refused"],False,0),(["ok"],True,0),(["partial_write"],False,1),
                                 (["lost_response"],False,1),([401],False,1),([429],False,1),([503],False,1)]:
            with self.subTest(fault=faults,tls=tls),fixture(faults,tls) as (w,l,m):
                with self.assertRaises((RequestUnresolved, APIStatusError)):
                    m.complete_json("fixture","public")
                self.check_counts(l,"unknown")
                self.assertEqual((len(w.connects),len(w.posts)),(1,posts))

    def test_slot_end_budget_guard_or_log_failure_prevents_second_dial(self):
        for mode in ("deadline","guard","journal"):
            with self.subTest(mode=mode),fixture(["timeout"]) as (w,l,m):
                if mode == "deadline":
                    l.fault.deadline["deadline_wall_s"]=100.25
                if mode == "guard":
                    def guard():
                        if w.connects:
                            raise PermissionError("fixture dispatch budget exhausted")
                    m.backend.guard=guard
                if mode == "journal":
                    def log(row):
                        if row["event"] == "tcp_timeout_before_stream":
                            raise OSError("fixture journal unavailable")
                    m.backend.record=log
                with self.assertRaises(RequestUnresolved):
                    m.complete_json("fixture","public")
                self.check_counts(l,"unknown")
                self.assertEqual((len(w.connects),len(w.posts)),(1,0))
                w.sockets[0].close.assert_called_once()

    def test_dns_failure_and_missing_budget_never_dial(self):
        for fault in ("dns", "expired"):
            with self.subTest(fault=fault),fixture([]) as (w,l,m):
                if fault == "dns":
                    m.backend.resolve.side_effect = httpcore.ConnectTimeout()
                else:
                    l.fault.deadline["deadline_wall_s"] = 99.
                with self.assertRaises(RequestUnresolved):
                    m.complete_json("fixture","public")
                self.check_counts(l,"unknown")
                self.assertFalse(w.sockets)

    def test_second_acquisition_or_unowned_dial_rejected(self):
        with fixture(["ok"]) as (w,l,m):
            def dial():
                return m.backend.connect_tcp(HOST,443,timeout=5)
            with self.assertRaises(PermissionError):
                dial()
            with m.backend.sending("fixture",105):
                dial().close()
                with self.assertRaises(PermissionError):
                    dial()
            self.assertEqual(len(w.connects),1)

    def test_late_dns_cannot_open_sockets_or_spawn_unbounded_workers(self):
        release, done = Event(), Event()
        def lookup(*args, **kwargs):
            try:
                release.wait(2)
                return ADDR
            finally:
                done.set()
        resolver=candidate.BoundedResolver()
        with patch.object(socket,"getaddrinfo",side_effect=lookup) as calls:
            try:
                with self.assertRaisesRegex(httpcore.ConnectTimeout,"DNS deadline"):
                    resolver(HOST,443,.02)
                with self.assertRaisesRegex(httpcore.ConnectTimeout,"outstanding"):
                    resolver(HOST,443,.02)
                self.assertEqual(calls.call_count,1)
            finally:
                release.set()
                self.assertTrue(done.wait(2))
