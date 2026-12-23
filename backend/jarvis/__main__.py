"""Arranque del servidor: `python -m jarvis`."""

from __future__ import annotations

import fcntl
import os
import sys

import uvicorn

from .api.app import create_app
from .core.config import Config
from .core.logs import configure


def main() -> int:
    config = Config.load()
    config.ensure_dirs()
    configure(config.logs_dir)
    # Dos JARVIS sobre los mismos datos se pisarían: el segundo se niega a arrancar.
    lock = open(config.data_dir / "jarvis.lock", "a+")  # noqa: SIM115 (vive lo mismo que el proceso)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print("JARVIS ya está en marcha con estos datos.", file=sys.stderr)
        return 1
    lock.truncate(0)
    lock.write(str(os.getpid()))
    lock.flush()
    print(f"JARVIS en http://127.0.0.1:{config.port}", flush=True)
    uvicorn.run(
        create_app(config),
        host=config.host,
        port=config.port,
        log_config=None,
        access_log=False,
        server_header=False,
        ws_max_size=65_536,
        timeout_graceful_shutdown=4,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
