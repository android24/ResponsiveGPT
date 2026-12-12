"""Prospective R4 transport candidate. No CLI, account loading, or paid-plan entry."""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from importlib.metadata import version
import math
from pathlib import Path
from queue import Empty, SimpleQueue
import socket
from threading import BoundedSemaphore, Thread

import httpcore
from httpcore._backends.sync import SyncStream

from responsivegpt.application.g6_cloud_runtime import DevelopmentChatModel, G6_BASE_URL
from responsivegpt.application.g6_host_runtime import wall_seconds
from responsivegpt.infrastructure.atomic_io import append_json_record


class BoundedResolver:
    """The worker only resolves names. A late result cannot open a connection."""
    def __init__(self):
        self.available = BoundedSemaphore(1)

    def __call__(self, host, port, timeout):
        if not self.available.acquire(blocking=False):
            raise httpcore.ConnectTimeout("Previous DNS lookup still outstanding")
        result = SimpleQueue()

        def resolve():
            try:
                result.put((socket.getaddrinfo(host, port, type=socket.SOCK_STREAM,
                                               proto=socket.IPPROTO_TCP), None))
            except Exception as exc:
                result.put((None, exc))
            finally:
                self.available.release()

        try:
            Thread(target=resolve, daemon=True).start()
        except BaseException:
            self.available.release()
            raise
        try:
            addresses, error = result.get(timeout=timeout)
        except Empty:
            raise httpcore.ConnectTimeout("DNS deadline") from None
        if error:
            raise httpcore.ConnectError("DNS failed") from error
        return addresses


@dataclass
class Attempt:
    id: str
    slot_deadline: float
    used: bool = False


class PreSendBackend(httpcore.NetworkBackend):
    """One fresh connection acquisition per owned send; no access to HTTP bytes."""
    def __init__(self, *, guard, record, clock=wall_seconds, socket_factory=socket.socket):
        self.guard, self.record, self.clock = guard, record, clock
        self.resolve = BoundedResolver()
        self.socket_factory = socket_factory
        self.owner = ContextVar("r4_presend_owner", default=None)

    @contextmanager
    def sending(self, attempt_id, slot_deadline):
        if not attempt_id or not math.isfinite(slot_deadline) or self.owner.get() is not None:
            raise PermissionError("Missing or nested R4 request ownership")
        token = self.owner.set(Attempt(attempt_id, slot_deadline))
        try:
            yield
        finally:
            self.owner.reset(token)

    def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        owner = self.owner.get()
        if (owner is None or owner.used or (host, port) != ("api.highwayapi.ai", 443)
                or local_address is not None or socket_options or timeout != 5):
            raise PermissionError("Unbound R4 connection acquisition")
        owner.used = True
        start = self.clock()
        end = min(start + 5, owner.slot_deadline)

        def remaining(deadline):
            left = deadline - self.clock()
            if left <= 0:
                raise httpcore.ConnectTimeout("Pre-send time budget expired")
            return left

        def log(n, event):
            self.record(dict(attempt_id=owner.id, dial=n, event=event,
                             elapsed_ms=round(1000 * (self.clock()-start), 3)))

        # Use the same numeric endpoint on both dials. DNS, TLS and HTTP
        # exceptions cannot enter the socket.connect timeout handler below.
        self.guard()
        log(0, "resolve_started")
        try:
            addresses = self.resolve(host, port, remaining(end))
        except (httpcore.ConnectTimeout, httpcore.ConnectError):
            log(0, "resolve_failed")
            raise
        log(0, "resolve_completed")
        if not addresses:
            raise httpcore.ConnectError("DNS returned no endpoint")
        family, kind, proto, _, address = addresses[0]
        if family not in (socket.AF_INET, socket.AF_INET6) or kind != socket.SOCK_STREAM or proto != socket.IPPROTO_TCP:
            raise httpcore.ConnectError("Unexpected resolver result")
        socket.inet_pton(family, address[0])  # Never trigger DNS inside the socket dial.
        if address[1] != port:
            raise PermissionError("Unbound port")
        for n in (1, 2):
            self.guard()
            dial_end = min(end, start + 2.5) if n == 1 else end
            remaining(dial_end)
            sock = self.socket_factory(family, kind, proto)
            try:
                log(n, "dial_started")
                sock.settimeout(remaining(dial_end))
                try:
                    sock.connect(address)
                except TimeoutError as exc:
                    log(n, "tcp_timeout_before_stream")
                    if n == 2:
                        raise httpcore.ConnectTimeout("Second TCP dial timed out") from exc
                    continue
                except OSError as exc:
                    log(n, "tcp_failed_no_retry")
                    raise httpcore.ConnectError("TCP dial failed") from exc
                remaining(dial_end)
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                self.guard()
                log(n, "tcp_connected")
                remaining(end)
                stream = SyncStream(sock)
                sock = None  # Ownership now passes to httpcore for TLS/HTTP.
                return stream
            finally:
                if sock is not None:
                    sock.close()


def attach_to_fresh_client(client, backend):
    if (version("httpx"), version("httpcore")) != ("0.27.0", "1.0.2"):
        raise PermissionError("Unqualified HTTP stack")
    # httpx 0.27 does not expose a network_backend constructor parameter.
    # Preserve its TLS context, HTTP/1.1, connection pool and exception mapping.
    pool = client._transport._pool
    if (client.trust_env or client.follow_redirects or type(pool) is not httpcore.ConnectionPool
            or pool._retries != 0 or pool.connections or pool._http2 or not pool._ssl_context.check_hostname):
        raise PermissionError("Unexpected direct transport stack or previously used pool")
    pool._network_backend = backend


class PreSendCandidateModel(DevelopmentChatModel):
    """Fixture-tested SDK adapter; legacy and currently sealed plans never select it."""
    def __init__(self, **kwargs):
        if (kwargs.get("max_retries") != 0 or kwargs.get("fallback_model") is not None
                or kwargs.get("primary_model") != "gpt-5.2" or kwargs.get("transport", "openai_chat") != "openai_chat"
                or kwargs.get("base_url") != G6_BASE_URL or not kwargs.get("request_ledger")):
            raise PermissionError("Candidate requires the pinned direct no-replay SDK path")
        super().__init__(**kwargs)
        try:
            guard = self.request_ledger.fault
            journal = Path(self.request_ledger.path).parent / "g6-presend-dials.jsonl"
            self.backend = PreSendBackend(guard=lambda: guard("dispatch_started"),
                                         record=lambda row: append_json_record(journal, row))
            if self.client.max_retries != 0:
                raise PermissionError("SDK retries enabled")
            attach_to_fresh_client(self.client._client,self.backend)
        except BaseException:
            self.client.close()
            raise

    def _send_request(self, kwargs):
        with self.backend.sending(self.last_attempt_id, self.request_ledger.fault.deadline["deadline_wall_s"]):
            return super()._send_request(kwargs)
