"""Passive, request-owned timings of the native calls on the synchronous G6 SDK path."""
import _socket
import _ssl
import logging
from pathlib import Path
import socket
import ssl
import sys
import threading
import time

from httpcore._sync.http11 import HTTP11Connection

from ..infrastructure.atomic_io import append_json_record
from ..infrastructure.llm_jiekou import JiekouChatModel

_sender = JiekouChatModel._send_request.__code__
_http11 = HTTP11Connection.handle_request.__code__
_native_phases = {
    _socket.getaddrinfo: 'dns',
    _socket.socket.connect: 'tcp',
    _ssl._SSLSocket.do_handshake: 'tls_handshake',
}
_lock = threading.Lock()
_tool_id = None
_pending = threading.local()


class ConnectionJournal:
    def __init__(self, root, role):
        self.path = Path(root) / f'g6-connection-{role}.jsonl'
        self.role = role
        self.write_warning = False
        enabled = _install()
        self.record(None, 'observer', 'enabled' if enabled else 'unavailable')

    def record(self, attempt, phase, event, **fields):
        try:
            append_json_record(self.path, dict(schema=1, role=self.role, attempt_id=attempt,
                               phase=phase, event=event, monotonic_ns=time.monotonic_ns(), **fields))
        except OSError:
            # A telemetry write cannot change a dispatched request's ledger disposition.
            if not self.write_warning:
                logging.getLogger(__name__).warning('G6 connection telemetry write failed')
                self.write_warning = True


def _owner(frame):
    # Workers may share a process with unrelated clients in tests. Attribute only
    # inside the actual SDK sender, using its already-dispatched ledger attempt.
    while frame is not None:
        if frame.f_code is _sender:
            model = frame.f_locals['self']
            guard = getattr(model.request_ledger, 'fault', None)
            journal = getattr(guard, 'connection_journal', None)
            if journal is not None and model.last_attempt_id:
                return journal, model.last_attempt_id
            return None
        frame = frame.f_back
    return None


def _entered(code, offset):
    owner = _owner(sys._getframe(1))
    if owner:
        journal, attempt = owner
        journal.record(attempt, 'sdk_send' if code is _sender else 'http11_exchange', 'started')


def _calling(code, offset, function, first_arg):
    phase = _native_phases.get(function) if type(function) in _callable_types else None
    if phase is None:
        return
    owner = _owner(sys._getframe(1))
    if owner:
        journal, attempt = owner
        journal.record(attempt, phase, 'started')
        _pending.call = (id(sys._getframe(1)), offset, function, journal, attempt, phase, time.monotonic_ns())


_callable_types = {type(func) for func in _native_phases}


def _ended(event, frame_id, offset, function):
    pending = getattr(_pending, 'call', None)
    if pending is None or pending[0] != frame_id or pending[1] != offset or pending[2] is not function:
        return
    elapsed = time.monotonic_ns() - pending[-1]
    del _pending.call
    _, _, _, journal, attempt, phase, _ = pending
    journal.record(attempt, phase, event, duration_ns=elapsed)


def _returned(code, offset, function, first_arg):
    _ended('completed', id(sys._getframe(1)), offset, function)


def _raised(code, offset, function, first_arg):
    _ended('failed', id(sys._getframe(1)), offset, function)


def _install():
    # Local PEP 669 events observe existing calls without replacing the resolver,
    # transport, TLS configuration, or another tool's profiling callbacks.
    global _tool_id
    monitor = getattr(sys, 'monitoring', None)
    if monitor is None:
        return False
    with _lock:
        if _tool_id is not None:
            return True
        for slot in (3, 4):
            try:
                monitor.use_tool_id(slot, 'responsivegpt.g6.connection')
                break
            except ValueError:
                continue
        else:
            return False
        events = monitor.events
        for event, callback in ((events.PY_START, _entered), (events.CALL, _calling),
                                (events.C_RETURN, _returned), (events.C_RAISE, _raised)):
            monitor.register_callback(slot, event, callback)
        for code in (_sender, _http11):
            monitor.set_local_events(slot, code, events.PY_START)
        for func in (socket.getaddrinfo, socket.create_connection, ssl.SSLSocket.do_handshake):
            monitor.set_local_events(slot, func.__code__, events.CALL)
        _tool_id = slot
        return True
