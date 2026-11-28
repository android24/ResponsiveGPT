"""Two other tools already own the nonreserved monitoring slots."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parents[2]/'src'))
from responsivegpt.application.g6_transport_observer import ConnectionJournal

monitor=sys.monitoring
for slot in (3,4):
    monitor.use_tool_id(slot,'existing-tool-'+str(slot))
try:
    with TemporaryDirectory() as tmp:
        j=ConnectionJournal(tmp,'fast')
        result=json.loads(j.path.read_text())
        assert result['event']=='unavailable' and all(monitor.get_tool(s)=='existing-tool-'+str(s) for s in (3,4))
        print(json.dumps({'occupied_tool_ids_preserved':True,'record':result}))
finally:
    for slot in (3,4):
        monitor.free_tool_id(slot)
