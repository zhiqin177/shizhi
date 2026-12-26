"""Fair retry order for a single, already authorized folder. Never a file receipt."""

import os

from app.services.research import digest
from app.tools.documents import ReadIssue

ORDER = "folder_retry_v1"
# Match direct_files' existing directory-entry bound, including when names churn.
MAX_RETRIES = 2000


def _key(item):
    return digest("folder-retry", os.fsencode(item.name).hex())


class FolderRetries:
    """Try unvisited siblings first, then retry failures in least-recently-tried order."""

    def __init__(self, source, on_error):
        prior = source.checkpoint.get(ORDER, {})
        names = prior.get("names", ()) if prior.get("grant") == source.version else ()
        self.pending = dict.fromkeys(names)
        self.deferred = set()
        self.on_error = on_error

    def defer(self, source=None):
        # After a deadline, run() persists this hint when closing the task. Other
        # failures and unfinished receipts persist it in their current transaction.
        key = self.current
        self.deferred.add(key)
        self.pending.pop(key, None)
        self.pending[key] = None
        if len(self.pending) > MAX_RETRIES:
            self.pending.pop(next(iter(self.pending)))
        if source is not None:
            self.store(source)

    def store(self, source):
        checkpoint = dict(source.checkpoint)
        if self.pending:
            checkpoint[ORDER] = {"grant": source.version, "names": list(self.pending)}
        else:
            checkpoint.pop(ORDER, None)
        source.checkpoint = checkpoint

    def paths(self, entries, active):
        # Retain only paths yielded by this scan. Never build a path from a saved key.
        prior = self.pending.copy()
        waiting = {}
        overflow = False
        entries = iter(entries)
        while True:
            try:
                item = next(entries)
            except StopIteration:
                break
            except ReadIssue as exc:
                if exc.code != "scan_limit":
                    raise
                overflow = True
                break
            key = _key(item)
            if key in prior:
                active()
                waiting[key] = item
            else:
                self.current = key
                yield item
        for key in prior:
            if key in waiting:
                self.current = key
                yield waiting[key]
            if key not in self.deferred:
                self.pending.pop(key, None)
        if overflow:
            raise ReadIssue("scan_limit")
