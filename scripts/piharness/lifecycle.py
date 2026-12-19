"""Exclusive model transitions and bounded status events."""
from contextlib import contextmanager
import logging
from logging.handlers import RotatingFileHandler
import os
import time
from .config import write_settings


@contextmanager
def transition(logs):
    logs.mkdir(exist_ok=True, parents=True)
    with (logs / "model.lock").open("a+b") as stream:
        if os.name == "nt":
            import msvcrt
            stream.seek(0)
            try:
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise RuntimeError("Another model operation is running") from exc
        else:
            import fcntl
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def event(logs, stage, detail="", level=logging.INFO):
    try:
        handler = RotatingFileHandler(logs / "events.log", maxBytes=512000, backupCount=3, encoding="utf8")
        try:
            handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
            handler.handle(logging.LogRecord("runtime", level, "", 0, "%s %s", (stage, detail), None))
        finally:
            handler.close()
        write_settings(logs / "status.json", {"stage": stage, "detail": detail, "time": time.time()})
    except OSError:
        pass
