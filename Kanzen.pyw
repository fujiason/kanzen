"""Kanzen — search, download, organise into volumes and convert manga with KCC.

    Kanzen              open the app window
    Kanzen --browser    use your web browser instead of a window
    Kanzen --kcc ARGS   run Kindle Comic Converter's command line (used internally for conversions)
"""
import multiprocessing
import sys
from pathlib import Path

if __name__ == "__main__":
    multiprocessing.freeze_support()      # KCC uses worker processes; needed inside the packaged app
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    if "--kcc" in sys.argv:
        from kanzen import kcc
        kcc.cli(sys.argv[sys.argv.index("--kcc") + 1:])
    else:
        from kanzen import desktop
        desktop.main(sys.argv[1:])
