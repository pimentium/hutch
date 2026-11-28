"""Tell a supervisor that the service is up: write a small file once both listeners are running.

Used by the self-updating container: after a deployment it waits for this file (newer than the process start) before it
keeps the new version. Without a ready file setting nothing is written.
"""

from __future__ import annotations

import logging
import os
import time
from pathlib import Path

LOG = logging.getLogger("hutch.ready")


def WriteReadyFile(path: Path | None) -> bool:
    """Atomically write the current time to path. False when there is no path or it can't be written; never raises."""
    if path is None:
        return False
    temp = path.with_name(f"{path.name}.tmp{os.getpid()}")
    try:
        temp.write_text(f"{time.time():.3f}\n", encoding="utf-8")
        os.replace(temp, path)
    except OSError as error:
        LOG.warning("Could not write the ready file %s: %s", path, error)
        try:
            temp.unlink()
        except OSError:
            pass
        return False
    return True
