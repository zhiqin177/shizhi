"""One short-lived, server-side selection list per signed-in desktop session."""

import threading
import time
from dataclasses import dataclass, replace

from app.core.errors import AppError

TTL = 15 * 60
MAX_SESSIONS = 8
# Up to 512 initial rows, plus a bounded one-time selection of 128 children.
MAX_OFFERS = 512 + 128


def expired():
    return AppError("project_list_stale", "项目清单已变化或失效，请重新识别。", 409)


@dataclass(frozen=True, repr=False)
class Offer:
    source_id: str
    version: int
    name: str
    location: str | None
    scope: str = "follow_selected_once"
    identity: str | None = None


@dataclass(repr=False)
class Batch:
    items: dict[str, Offer]
    expires: float
    timer: threading.Timer


class Offers:
    """Neither the opaque id alone nor any client-supplied path grants access."""

    def __init__(self):
        self._lock = threading.Lock()
        self._batches = {}
        self._closed = False

    def _expire(self, key, items):
        with self._lock:
            batch = self._batches.get(key)
            if batch is not None and batch.items is items:
                del self._batches[key]

    def put(self, key, items):
        with self._lock:
            if self._closed:
                raise expired()
            if old := self._batches.pop(key, None):
                old.timer.cancel()
            if not items:
                return
            if len(self._batches) >= MAX_SESSIONS:
                self._batches.pop(next(iter(self._batches))).timer.cancel()
            timer = threading.Timer(TTL, self._expire, (key, items))
            timer.daemon = True
            self._batches[key] = Batch(items, time.monotonic() + TTL, timer)
            try:
                timer.start()
            except RuntimeError:
                del self._batches[key]
                raise expired() from None

    def _check(self, key, batch):
        if not batch or self._batches.get(key) is not batch or time.monotonic() >= batch.expires:
            raise expired()

    def selected(self, key, request):
        with self._lock:
            batch = self._batches.get(key)
            self._check(key, batch)
            picked = {}
            for group in request.selected:
                for token in group.ids:
                    item = batch.items.get(token)
                    if (
                        not item
                        or item.scope != request.scope
                        or item.source_id != group.source_id
                        or item.version != group.version
                    ):
                        raise expired()
                    picked[token] = item
            return batch, picked

    def check(self, key, batch):
        with self._lock:
            self._check(key, batch)

    def finish(self, key, batch, picked, review):
        # The picker mutex serializes submissions. Retire consumed choices, retaining only
        # an explicit, single-project decision bound to the inspected directory identity.
        with self._lock:
            self._check(key, batch)
            for token, item in picked.items():
                if token in review:
                    scope, identity = review[token]
                    batch.items[token] = replace(item, scope=scope, identity=identity)
                else:
                    del batch.items[token]
            if not batch.items:
                self._batches.pop(key).timer.cancel()

    def expand(self, key, batch, token, choices):
        # Each selected container may be expanded once; it does not renew the session.
        with self._lock:
            self._check(key, batch)
            if (
                token not in batch.items
                or batch.items[token].scope != "inspect_contents_once"
                or len(batch.items) + len(choices) - 1 > MAX_OFFERS
                or batch.items.keys() & choices.keys()
            ):
                raise expired()
            del batch.items[token]
            batch.items.update(choices)
            if not batch.items:
                self._batches.pop(key).timer.cancel()

    def close(self):
        with self._lock:
            self._closed = True
            for batch in self._batches.values():
                batch.timer.cancel()
            self._batches.clear()
