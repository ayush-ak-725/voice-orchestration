"""Central logging setup.

One knob: LOG_LEVEL (DEBUG | INFO | WARNING | ...). All app loggers live under
the "sara" namespace so you can raise/lower their verbosity independently of
noisy third-party libraries. We attach our own handler (propagate=False) so the
logs show consistently whether you run via uvicorn, the LiveKit worker, pytest,
or a plain script.

Usage in modules:
    from .logging_config import get_logger
    logger = get_logger(__name__)        # -> "sara.<module>"
"""
from __future__ import annotations

import logging
import os

_ROOT = "sara"
_FORMAT = "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s"
_DATEFMT = "%H:%M:%S"


def configure_logging(level: str | None = None) -> logging.Logger:
    """Idempotently configure the 'sara' logger tree. Safe to call many times."""
    lvl = (level or os.getenv("LOG_LEVEL", "INFO")).upper()
    root = logging.getLogger(_ROOT)
    if not root.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter(_FORMAT, _DATEFMT))
        root.addHandler(handler)
        root.propagate = False  # don't double-print through the global root logger
    root.setLevel(lvl)
    return root


def get_logger(name: str) -> logging.Logger:
    """Return a child logger under the 'sara' namespace."""
    short = name.split(".")[-1]  # e.g. "app.router" -> "router"
    return logging.getLogger(f"{_ROOT}.{short}")
