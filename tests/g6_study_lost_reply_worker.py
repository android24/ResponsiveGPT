"""Run the actual supervised frame loop; drop only the fast local HTTP response."""
from contextlib import contextmanager
import socket
import sys
from unittest.mock import patch


if __name__=="__main__":
    from scripts.audit_g6_dev05_evaluator_handoff import guard
    sys.addaudithook(lambda e,a: None if e=="socket.__new__" and a[1]==socket.AF_UNIX else guard(e,a))
    import httpx
    from tests import g6_disclosed_full_runner as fixture, g6_sdk_supervisor_worker as worker
    from tests.test_g6_sdk_release import append_json_record

    original = fixture.fixture_clients

    @contextmanager
    def dropped(root,cfg):
        def receive(_,request):
            assert str(request.url)==fixture.rt.G6_BASE_URL+"/chat/completions"
            append_json_record(root/"lost-fast.jsonl",dict(wire_sha256=fixture.owner.digest(request.content)))
            raise httpx.ReadTimeout("injected loss after local receipt",request=request)
        with original(root,cfg),patch.object(httpx.HTTPTransport,"handle_request",receive):
            yield

    with patch.object(fixture,"fixture_clients",dropped):
        worker.main(sys.argv[1:])
