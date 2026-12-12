"""In-memory HTTP peer for the G6 pre-send qualification, including the spawned worker."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import socket
import sys
from types import SimpleNamespace
from unittest.mock import patch

from responsivegpt.application import g6_cloud_contract as contract, g6_cloud_runtime as runtime, g6_presend_plan as presend
from responsivegpt.infrastructure.atomic_io import append_json_record
from scripts import g6_presend_transport as adapter
from tests.test_g6_cloud_development import environment, fake_sdk
from responsivegpt.infrastructure.contract_transport import ContractTransport


def deny_network():
    def deny(event, args):
        if event in ("socket.connect","socket.getaddrinfo","socket.bind","socket.sendto"):
            raise PermissionError("Network disabled in G6 transport fixture")
    sys.addaudithook(deny)


class Socket:
    def __init__(self, model, role, root, timeout):
        self.model, self.role, self.root, self.timeout = model, role, root, timeout
        self.incoming = bytearray()
        self.reply = b""
        self.provider = fake_sdk(root,base_url=contract.G6_BASE_URL)

    def connect(self, address):
        if self.timeout:
            raise TimeoutError("injected first pre-stream dial failure")

    def settimeout(self, seconds): pass
    def setsockopt(self, *args): pass
    def close(self): pass

    def send(self, data):
        self.incoming.extend(data)
        headers,sep,body=self.incoming.partition(b"\r\n\r\n")
        if sep:
            lines=headers.split(b"\r\n")
            assert lines[0]==b"POST /openai/chat/completions HTTP/1.1"
            size=int(next(h.split(b":")[1] for h in lines if h.lower().startswith(b"content-length:")))
            if len(body)>=size:
                assert len(body)==size
                reply=self.provider.chat.completions.create(**json.loads(body))
                payload=json.dumps(dict(id="mechanical",object="chat.completion",created=1,model=reply.model,
                    choices=[dict(index=0,finish_reason="stop",message=dict(role="assistant",content=reply.choices[0].message.content))],
                    usage=vars(reply.usage))).encode()
                self.reply=b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: "+str(len(payload)).encode()+b"\r\n\r\n"+payload
                self.incoming.clear()
                append_json_record(self.root/("wire-"+self.role+".jsonl"), dict(attempt_id=self.model.last_attempt_id,pid=os.getpid()))
        return len(data)

    def recv(self, size):
        part,self.reply=self.reply[:size],self.reply[size:]
        return part


def attach(model, role, root):
    assert type(model) is adapter.PreSendCandidateModel
    assert model.request_ledger.fault.r4_dispatch_budget
    attempts = 0
    def factory(*args):
        nonlocal attempts
        attempts += 1
        return Socket(model,role,root,attempts==1)
    model.backend.resolve=lambda *args:[(socket.AF_INET,socket.SOCK_STREAM,socket.IPPROTO_TCP,"",("127.0.0.1",443))]
    model.backend.socket_factory=factory
    with (root/("transport-"+role+".json")).open("x") as stream:
        json.dump(dict(role=role,pid=os.getpid(),model_class=type(model).__name__,sdk_retries=model.client.max_retries,
                       plan=model.request_ledger.fault.config["g6_binding"]["plan_sha256"],
                       presend=model.request_ledger.fault.config["g6_binding"]["presend"],spend_guard=True),stream)


@contextmanager
def fixture(path,root):
    token=presend.fixture_context.set((Path(path).resolve(),attach))
    transport=ContractTransport(root)
    def embed(url,*,json,timeout):
        transport._record("embedding",json,{"embedding":[3.,4.,1.]})
        return SimpleNamespace(text='{"embedding":[3.0,4.0,1.0]}',raise_for_status=lambda:None)
    orig=adapter.SyncStream.get_extra_info
    def tls(stream,ssl_context,server_hostname,timeout):
        assert ssl_context.check_hostname and server_hostname=="api.highwayapi.ai"
        return stream
    try:
        with patch.object(contract,"load_private_env",return_value=environment()), \
             patch.object(adapter.SyncStream,"start_tls",tls), \
             patch.object(adapter.SyncStream,"get_extra_info",lambda stream,key:False if key=="is_readable" else orig(stream,key)), \
             patch("responsivegpt.infrastructure.embed_ollama.requests.Session",side_effect=lambda:SimpleNamespace(post=embed)):
            yield
    finally:
        presend.fixture_context.reset(token)


def worker(pipe,root,run_id,identity_hash,config,fault_spec=None):
    deny_network()
    with fixture(config["g6_binding"]["plan_path"],Path(root)):
        runtime.slow_worker(pipe,root,run_id,identity_hash,config,fault_spec)


class FixtureWorker(runtime.G6SlowProcess):
    entry=staticmethod(worker)
