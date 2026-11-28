"""Run real SDK POSTs only to an ephemeral TLS loopback fixture. No production settings."""
from contextlib import ExitStack, closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
from unittest.mock import patch

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
sys.path[:0]=[str(ROOT/'src'),str(ROOT)]
from httpx._config import SSLConfig
from responsivegpt.application import g6_cloud_contract as contract, g6_cloud_runtime as runtime, g6_window_candidate as candidate
from responsivegpt.infrastructure.request_ledger import RequestUnresolved
from responsivegpt.interface import g6_cloud_development as cli
from tests.test_g6_cloud_development import environment

CASES=('reuse','dns_error','tcp_error','fallback','tls_error','tls_timeout','post_connect_close')

class Handler(BaseHTTPRequestHandler):
    protocol_version='HTTP/1.1'
    def do_POST(self):
        self.rfile.read(int(self.headers['Content-Length']))
        self.server.posts+=1
        if self.server.case=='post_connect_close':
            self.close_connection=True
            return
        body=json.dumps(dict(id='local',model='gpt-5.2',object='chat.completion',created=1,
                choices=[dict(index=0,finish_reason='stop',message=dict(role='assistant',content='{}'))],
                usage=dict(prompt_tokens=2,completion_tokens=1,total_tokens=3))).encode()
        self.send_response(200)
        self.send_header('Content-Type','application/json')
        self.send_header('Content-Length',str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def log_message(self,*args):
        pass

def execute(case, base, cert, key, role):
    with ExitStack() as stack:
        tmp=Path(stack.enter_context(tempfile.TemporaryDirectory()))
        server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        stack.callback(server.server_close)
        ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(cert,key)
        server.socket=ctx.wrap_socket(server.socket,server_side=True)
        server.case=case
        server.posts=0
        threading.Thread(target=server.serve_forever,daemon=True).start()
        stack.callback(server.shutdown)
        quiet=stack.enter_context(closing(socket.socket()))
        quiet.bind(('127.0.0.1',0))
        if case=='tls_timeout':
            quiet.listen(1) # TCP completes, no peer TLS handshake.
        port=quiet.getsockname()[1] if case in ('tcp_error','tls_timeout') else server.server_port
        url=f'https://127.0.0.1:{port}/v1'
        old=ROOT/'docs/verification/20261109_g6_cloud_entry_v1/offline-final/fixtures/g6_cloud_raw/full_history_direct/declared-inputs/exposure-index.json'
        sources=(json.loads(old.read_bytes()),json.loads((cli.POOL/'pool.json').read_bytes()))
        stack.enter_context(patch.object(contract,'load_private_env',return_value=environment()))
        with patch.object(cli,'collect_exposure',return_value=sources):
            cli.prepare(tmp/'study',units=1,window_candidate=True)
        path=tmp/'study/development-plan.json'
        plan=contract.validate_plan(path)
        cli.authorize(path,approved_sha256=contract.sha(path),approval_text='Ephemeral loopback fixture only')
        sid=plan['slots'][0]['slot_id']
        cfg=cli.slot_config(path,path.with_name('authorization.json'),sid)
        root=path.parent/'runs'/sid
        root.mkdir(parents=True)
        token=candidate.opening_slot.set((root.resolve(),contract.sha(path)))
        stack.callback(candidate.opening_slot.reset,token)
        env,settings=contract.settings_for(cfg)
        stack.enter_context(patch.object(runtime,'settings_for',return_value=(env,dict(settings,base_url=url,api_key='loopback-test-token'))))
        if case!='tls_error':
            stack.enter_context(patch.object(SSLConfig,'DEFAULT_CA_BUNDLE_PATH',cert))
        if role=='slow':
            bootstrap,*_,ledger,_=runtime.model_components(root,'local-test','fixed',cfg,role='fast')
            bootstrap.client.close()
            ledger.close()
        model,_,_,ledger,_=runtime.model_components(root,'local-test','fixed',cfg,role=role)
        stack.callback(ledger.close)
        stack.callback(model.client.close)
        native_resolve=socket.getaddrinfo
        def resolve(host,port,*args):
            assert host=='127.0.0.1'
            if case=='dns_error':
                return native_resolve('not-a-number',port,flags=socket.AI_NUMERICHOST)
            values=native_resolve(host,port,*args)
            if case=='fallback':
                a=values[0]
                return [(*a[:4],quiet.getsockname()),*values]
            return values
        with patch.object(socket,'getaddrinfo',side_effect=resolve):
            try:
                assert model.complete_json('local-only-system','local-only-first')=={}
                if case=='reuse':
                    assert model.complete_json('local-only-system','local-only-second')=={}
            except RequestUnresolved:
                assert case not in ('reuse','fallback')
        data=ledger.rows()
        events=(root/f'g6-connection-{role}.jsonl').read_text()
        assert all(s not in events for s in ('loopback-test-token','local-only','127.0.0.1','https://'))
        traces=[json.loads(line) for line in events.splitlines()]
        assert traces[0]['event']=='enabled'
        wanted={'reuse':['dns:completed','tcp:completed','tls_handshake:completed'],
                'dns_error':['dns:failed'],'tcp_error':['dns:completed','tcp:failed'],
                'fallback':['dns:completed','tcp:failed','tcp:completed','tls_handshake:completed'],
                'tls_error':['dns:completed','tcp:completed','tls_handshake:failed'],
                'tls_timeout':['dns:completed','tcp:completed','tls_handshake:failed'],
                'post_connect_close':['dns:completed','tcp:completed','tls_handshake:completed']}[case]
        processed=[]
        for index,row in enumerate(data):
            sel=[r for r in traces if r['attempt_id']==row['attempt_id']]
            ending=[r for r in sel if 'duration_ns' in r]
            assert [r['phase']+':'+r['event'] for r in ending]==(wanted if index==0 else []),(case,sel)
            assert all(r['duration_ns']>=0 for r in ending)
            starts=[r['phase'] for r in sel if r['event']=='started']
            assert starts.count('sdk_send')==1 and starts.count('http11_exchange')==int(case in ('reuse','fallback','post_connect_close'))
            if case=='tls_timeout':
                assert ending[-1]['duration_ns']>=4_500_000_000
            processed.append(dict(id=row['attempt_id'],state=row['state'],reservation=row['reservation'],events=sel))
        assert set(r['attempt_id'] for r in traces[1:])=={row['attempt_id'] for row in data}
        assert len(data)==(2 if case=='reuse' else 1)
        assert server.posts=={'reuse':2,'fallback':1,'post_connect_close':1}.get(case,0)
        if case not in ('reuse','fallback'):
            assert data[0]['state']=='unknown' and ledger.summary()['reserved_tokens']>0
            try:
                model.complete_json('local-only-system','another')
            except RequestUnresolved:
                pass
            else:
                raise AssertionError('unresolved request was retried')
            assert len(ledger.rows())==1
        else:
            assert all(row['state']=='parsed' for row in data)
        error=root/'g6-transport-errors.jsonl'
        (base/(case+'.json')).write_text(json.dumps(dict(case=case,role=role,pid=__import__('os').getpid(),
            server_posts=server.posts,attempts=processed,ledger=ledger.summary(),sdk_error=json.loads(error.read_text()) if error.exists() else None),indent=2)+'\n')

if __name__=='__main__':
    if len(sys.argv)>1:
        _,case,out,cert,key,role=sys.argv
        execute(case,Path(out),Path(cert),Path(key),role)
    else:
        base=HERE/'loopback'
        base.mkdir(exist_ok=True)
        if any(base.iterdir()):
            raise FileExistsError('Loopback evidence already exists')
        with tempfile.TemporaryDirectory() as tmp:
            cert,key=Path(tmp)/'cert.pem',Path(tmp)/'key.pem'
            from cryptography import x509
            from cryptography.x509.oid import NameOID
            from cryptography.hazmat.primitives import hashes,serialization
            from cryptography.hazmat.primitives.asymmetric import rsa
            from datetime import datetime,timedelta,timezone
            from ipaddress import ip_address
            private=rsa.generate_private_key(public_exponent=65537,key_size=2048)
            name=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,'local fixture')])
            now=datetime.now(timezone.utc)
            signed=(x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(private.public_key())
                    .serial_number(x509.random_serial_number()).not_valid_before(now-timedelta(minutes=1))
                    .not_valid_after(now+timedelta(hours=1)).add_extension(x509.SubjectAlternativeName(
                        [x509.IPAddress(ip_address('127.0.0.1'))]),critical=False).sign(private,hashes.SHA256()))
            key.write_bytes(private.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
            cert.write_bytes(signed.public_bytes(serialization.Encoding.PEM))
            for i,case in enumerate(CASES):
                subprocess.run([sys.executable,'-B',__file__,case,str(base),str(cert),str(key),'slow' if i%2 else 'fast'],check=True)
                print(case,flush=True)
