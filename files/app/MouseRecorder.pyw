"""Entry point for PyInstaller and for running from source (pythonw MouseRecorder.pyw)."""
import sys
import os
from pathlib import Path

tcl = Path(__file__).resolve().parents[1] / 'runtime' / 'tcl'
os.environ['TCL_LIBRARY'] = str(tcl / 'tcl8.6')
os.environ['TK_LIBRARY'] = str(tcl / 'tk8.6')

from mouse_recorder.app import main

if __name__ == "__main__":
    sys.exit(main())
