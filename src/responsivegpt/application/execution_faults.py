"""Explicit local fault-injection helper, disabled unless supplied by a test."""
from pathlib import Path
import os,json,sqlite3


class ExecutionFault:
    def __init__(self,root,spec=None):self.root=Path(root);self.spec=spec
    def __call__(self,phase):
        if not self.spec or phase!=self.spec['phase']:return
        context=None;dbpath=self.root/'requests.sqlite'
        if dbpath.exists():
            with sqlite3.connect('file:'+str(dbpath)+'?mode=ro',uri=True) as db:
                row=db.execute('SELECT context FROM attempts ORDER BY rowid DESC LIMIT 1').fetchone()
                context=row[0] if row else None
        if self.spec.get('context') is not None and self.spec['context']!=context:return
        marker=self.root/('fault_'+self.spec.get('name',phase)+'.json')
        try:
            with marker.open('x') as out:
                json.dump({'phase':phase,'context':context,'pid':os.getpid(),'exit_code':84},out);out.flush();os.fsync(out.fileno())
        except FileExistsError:return
        os._exit(84)
