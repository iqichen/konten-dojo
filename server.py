"""Compatibility shim for legacy v4.0.x launchers invoking `python server.py --open`."""
from auto_update import ensure_satori_weights
from backend.__main__ import main

if __name__ == "__main__":
    if not ensure_satori_weights():
        raise SystemExit(1)
    main()
