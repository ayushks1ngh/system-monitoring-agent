"""Temp-file cleanup shared by the cluster agent and the remediation agent."""

import os
import stat
import time


def clear_old_tmp_files(older_than_hours: float = 24, root: str = "") -> float:
    """Delete regular files untouched for N hours (minimum 1). Returns MB freed.

    Sockets, FIFOs and symlinks are skipped: running services keep long-lived ones in /tmp.
    """
    root = root or os.environ.get("SMA_TMP_DIR", "/tmp")
    cutoff = time.time() - max(float(older_than_hours), 1) * 3600
    freed = 0
    for folder, _, files in os.walk(root):
        for name in files:
            path = os.path.join(folder, name)
            try:
                st = os.lstat(path)
                if stat.S_ISREG(st.st_mode) and max(st.st_mtime, st.st_atime) < cutoff:
                    os.remove(path)
                    freed += st.st_size
            except OSError:
                continue
    return round(freed / (1024**2), 1)
