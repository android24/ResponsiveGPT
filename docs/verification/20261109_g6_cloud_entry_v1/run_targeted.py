"""File-based unittest entry so multiprocessing spawn has a real main path."""
from pathlib import Path
import contextlib,io,json,os,socket,sys,types,unittest
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2]


def main():
    sys.path[:0]=[str(ROOT/'src'),str(ROOT)]
    package=types.ModuleType('tests');package.__path__=[str(ROOT/'tests')];sys.modules['tests']=package
    blocked=[]
    def deny(*a,**k):blocked.append(True);raise AssertionError('Network forbidden')
    socket.socket.connect=deny;socket.socket.connect_ex=deny;socket.create_connection=deny
    os.environ['RESPONSIVEGPT_TEST_EVIDENCE']=str(HERE/'targeted-fixtures-02')
    log=io.StringIO()
    with contextlib.redirect_stdout(log),contextlib.redirect_stderr(log):
        result=unittest.TextTestRunner(stream=log,verbosity=2).run(unittest.defaultTestLoader.loadTestsFromName('tests.test_g6_cloud_development'))
    (HERE/'targeted-02.log').write_text(log.getvalue())
    record=dict(command=sys.argv,run=result.testsRun,failures=len(result.failures),errors=len(result.errors),skipped=len(result.skipped),
        blocked_socket_attempts=len(blocked),exit_code=0 if result.wasSuccessful() and not blocked else 1)
    (HERE/'targeted-02.json').write_text(json.dumps(record,indent=2)+'\n')
    with (HERE/'commands.jsonl').open('a') as f:f.write(json.dumps(record)+'\n')
    print(log.getvalue());print(json.dumps(record));return record['exit_code']


if __name__=='__main__':raise SystemExit(main())
