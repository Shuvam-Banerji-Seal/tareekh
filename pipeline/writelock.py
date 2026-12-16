"""The collection's single-writer convention, as a context manager.

SQLite takes one writer, so every pass that writes takes an exclusive flock on
data/.writer.lock. Network passes used to run entirely under it, which on
2 October 2026 meant title recovery held the lock for 58 minutes and date
recovery for 33 while they waited on the archive, and the Tribune re-parse and
live ingest stalled behind them. A pass that fetches should hold the lock only
while it writes:

    with writer_lock():
        with conn:
            conn.executemany(...)

A process must not take this lock inside a command already run under
`flock data/.writer.lock`: flock locks belong to the open file, so the inner
request would wait for the outer one forever.
"""

import contextlib
import fcntl
import os

LOCK_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", ".writer.lock")


@contextlib.contextmanager
def writer_lock():
    with open(LOCK_PATH, "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)
