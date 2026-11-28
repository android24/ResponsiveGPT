"""Native resolver instrumentation without opening sockets or sending SDK traffic."""
import json
from pathlib import Path
import socket
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from responsivegpt.application.g6_transport_observer import ConnectionJournal
from responsivegpt.infrastructure.llm_jiekou import JiekouChatModel


class ConnectionObserverTests(unittest.TestCase):
    @unittest.skipUnless(hasattr(sys, 'monitoring'), 'PEP 669 requires CPython 3.12+')
    def test_native_resolver_error_is_scoped_to_selected_sender_and_redacted(self):
        def resolve(**kwargs):
            return socket.getaddrinfo('not-a-numeric-address', 0, flags=socket.AI_NUMERICHOST)

        with tempfile.TemporaryDirectory() as tmp:
            journal = ConnectionJournal(tmp, 'slow')
            guard = SimpleNamespace(connection_journal=journal)
            model = SimpleNamespace(transport='openai_chat', last_attempt_id='attempt-7',
                        request_ledger=SimpleNamespace(fault=guard),
                        client=SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=resolve))))
            with self.assertRaises(socket.gaierror):
                JiekouChatModel._send_request(model, {'user': 'secret-content'})
            with self.assertRaises(socket.gaierror):
                resolve()
            model.request_ledger = None
            with self.assertRaises(socket.gaierror):
                JiekouChatModel._send_request(model, {})
            body = journal.path.read_text()
            rows = [json.loads(line) for line in body.splitlines()]
            self.assertEqual([(r['phase'], r['event']) for r in rows],
                             [('observer','enabled'), ('sdk_send','started'), ('dns','started'), ('dns','failed')])
            self.assertTrue(all(r['attempt_id']=='attempt-7' for r in rows[1:]))
            self.assertGreaterEqual(rows[-1]['duration_ns'], 0)
            self.assertNotIn('secret-content', body)
            self.assertNotIn('not-a-numeric-address', body)

    def test_unavailable_monitor_is_explicit(self):
        with tempfile.TemporaryDirectory() as tmp, patch('responsivegpt.application.g6_transport_observer._install', return_value=False):
            journal = ConnectionJournal(tmp,'fast')
            self.assertEqual(json.loads(journal.path.read_text())['event'], 'unavailable')

    def test_unwritable_journal_preserves_caller_control_flow(self):
        with tempfile.TemporaryDirectory() as tmp, self.assertLogs('responsivegpt.application.g6_transport_observer',level='WARNING') as captured:
            journal = ConnectionJournal(Path(tmp)/'absent', 'fast')
            journal.record('test','tcp','failed')
            self.assertEqual(len(captured.records), 1)
