import importlib.util
from pathlib import Path
import socket
import ssl
import sys
import unittest

spec = importlib.util.spec_from_file_location("observation", Path(__file__).with_name("observe.py"))
o = importlib.util.module_from_spec(spec)
spec.loader.exec_module(o)


class Peer:
    def __init__(self, deliveries):
        self.time = 0.0
        self.deliveries = list(deliveries)
        self.sent = []
    def settimeout(self, t):
        assert t > 0
        self.limit = self.time + t
    def sendall(self, data):
        self.sent.append(data)
    def recv(self, size):
        if not self.deliveries or self.deliveries[0][0] > self.limit:
            self.time = self.limit
            raise TimeoutError
        self.time, data = self.deliveries.pop(0)
        return data


class Context:
    def wrap_bio(self, incoming, outgoing, *, server_hostname):
        assert server_hostname==o.HOST
        class Engine:
            calls = 0
            def do_handshake(self):
                self.calls += 1
                if self.calls == 1:
                    outgoing.write(b"hello-fixture")
                if incoming.read() == b"finish":
                    return
                raise ssl.SSLWantReadError
            def version(self): return "fixture"
            def selected_alpn_protocol(self): return "fixture"
        return Engine()


class Cases(unittest.TestCase):
    def run_case(self, deliveries, end_error=None):
        sock, row = Peer(deliveries),{}
        def snap():
            return dict(retrans_bytes=int(sock.time)*2,retrans_packets=int(sock.time))
        def run():
            o.handshake(sock,Context(),row,snap,lambda:sock.time)
        if end_error is None:
            run()
        else:
            with self.assertRaises(end_error): run()
        self.assertEqual(sock.sent,[b"hello-fixture"])
        return row

    def test_early(self):
        r = self.run_case([(0.15,b"finish")])
        self.assertEqual(r["first_peer_ms"],150)
        self.assertFalse(r["past_5s"])

    def test_first_byte_late_then_recovers(self):
        r = self.run_case([(7.2,b"finish")])
        self.assertEqual(r["first_peer_ms"],7200)
        self.assertEqual(r["status"],"ok")
        self.assertEqual(r["at_soft"]["retrans_packets"],5)
        self.assertEqual(r["tls_tx_retrans_delta"]["retrans_packets"],7)

    def test_stalls_after_first_byte(self):
        r = self.run_case([(1,b"partial")],TimeoutError)
        self.assertEqual(r["first_peer_ms"],1000)
        self.assertEqual(r["tls_ms"],12000)
        self.assertTrue(r["past_5s"])

    def test_no_bytes(self):
        self.assertIsNone(self.run_case([],TimeoutError)["first_peer_ms"])

    def test_eof_is_not_first_data(self):
        self.assertIsNone(self.run_case([(1,b"")],EOFError)["first_peer_ms"])

    def test_missing_counter_is_not_zero(self):
        self.assertIsNone(o.delta(None,{}))
        self.assertIsNone(o.delta(dict(retrans_bytes=2,retrans_packets=1),dict(retrans_bytes=1,retrans_packets=1)))

    @unittest.skipUnless(sys.platform=="darwin","macOS ABI")
    def test_native_layout(self):
        abi=o.layout()
        self.assertTrue(0<abi["size"]<=1024)
        for k in ("retrans_bytes","retrans_packets"):
            i,n=abi[k]
            self.assertTrue(n==8 and 0<=i<=abi["size"]-n)
        class Short:
            def getsockopt(self,*_): return b""
        self.assertIsNone(o.sample(Short(),abi))


if __name__ == "__main__":
    unittest.main()
