"""Independent bounded 900-frame cloud development entry; prepare makes no calls."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
sys.dont_write_bytecode=True
from responsivegpt.interface.g6_cloud_development import main
if __name__=='__main__':raise SystemExit(main())
