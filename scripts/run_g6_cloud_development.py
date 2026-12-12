"""Independent bounded 900-frame cloud development entry; prepare makes no calls."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
sys.dont_write_bytecode=True
from responsivegpt.interface.g6_cloud_development import main as cloud_main

def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if args[:1] == ['check-dev05-handoff']:
        from scripts.g6_dev05_launcher_handoff import main as check_handoff
        return check_handoff(args[1:])
    return cloud_main(args)

if __name__=='__main__':raise SystemExit(main())
