"""Bounded, per-database proof of a retained daily excerpt and its source."""

from collections import OrderedDict
from hashlib import sha256
from threading import Lock

# The old story fingerprint is always hexadecimal. Leave its removal marks
# intact and distinguish new, spelling-specific evidence in the same field.
EXACT = "s2"


def exact_key(key, title, excerpt):
    from app.services.research import digest

    if key.startswith(EXACT):
        return key
    return EXACT + digest("grok-story-v2", key, title, excerpt)[: 64 - len(EXACT)]


def legacy_key(item):
    from app.services.research import digest, normalized

    return digest(
        "grok-story-minute" if item.stated_time else "grok-story",
        item.channel,
        item.url,
        normalized(item.title),
        normalized(item.excerpt),
        item.facts,
        item.published_at if item.stated_date else None,
    )


def _proof(key, title, excerpt, url, channel):
    from app.services.research import digest

    return bytes.fromhex(digest(exact_key(key, title, excerpt), title, excerpt, url, channel))


# Enough for one maximum-length delivery even at four characters per item.
def daily_index(capacity=32_768):
    """Keep hashes and report order, never source text. Do not trust row IDs alone."""
    cache = OrderedDict()
    lock = Lock()
    weight = 0

    def index(owner, raw, stamp, received, encoding):
        nonlocal weight
        # Lazy imports keep database setup independent of the ingestion stack.
        from app.tools import daily
        from app.tools.documents import MAX_TEXT

        # SQLite CAST(body AS BLOB) uses the database's storage encoding.
        if isinstance(raw, str):
            raw = raw.encode(encoding)
        if not isinstance(raw, bytes) or not raw or len(raw) > MAX_TEXT * 4:
            return {}
        identity = (encoding, sha256(owner.encode()).digest(), sha256(raw).digest(), stamp, received)
        with lock:
            proofs = cache.get(identity)
            if proofs is not None:
                cache.move_to_end(identity)
        if proofs is None:
            try:
                body = raw.decode(encoding)
            except UnicodeDecodeError:
                return {}
            if len(body) > MAX_TEXT:
                return {}
            ordered = daily.sectioned(body)
            proofs = {}
            for position, parsed in enumerate(daily.parts(body, stamp, received), 1):
                # The old reader kept clock fields inside the excerpt. Its exact
                # spelling still proves a retained record, never a different time.
                for item in (parsed, parsed.prior_time):
                    if item is not None:
                        key = _proof(legacy_key(item), item.title, item.excerpt, item.url, item.channel)
                        proofs.setdefault(key, position if ordered else 0)
            # Parse without holding the lock. Concurrent readers can finish in
            # either order without mixing deliveries or charging for them twice.
            with lock:
                if identity not in cache and len(proofs) < capacity:
                    cache[identity] = proofs
                    weight += 1 + len(proofs)
                    while weight > capacity or len(cache) > 512:
                        _, removed = cache.popitem(last=False)
                        weight -= 1 + len(removed)
        return proofs

    return index


def daily_checker(capacity=32_768, *, index=None):
    """Full source check, including the last check before a preview can leave the app."""
    if index is None:
        index = daily_index(capacity)

    def check(owner, raw, stamp, received, key, title, excerpt, url, channel, *, encoding="utf-8"):
        proofs = index(owner, raw, stamp, received, encoding)
        return _proof(key, title, excerpt, url, channel) in proofs

    return check


def daily_reader(index, encoding, sequence=False):
    """Reuse just the last matching receipt inside one SQLite SELECT on one connection."""
    last = None
    bold = "**".encode(encoding)
    heading = "##".encode(encoding)
    count = "条".encode(encoding)
    plain = False
    proofs = None

    def read(ticket, entry, owner, stamp, received, key, title, excerpt, url, channel, *payload):
        nonlocal last, plain, proofs
        # SQLAlchemy binds a fresh ticket on every execution. Even an unchanged
        # row ID, version and stored digest cannot reuse a previous read's result.
        current = (ticket, entry, owner, stamp, received)
        if current != last:
            last, plain, proofs = current, False, None
        exact = key.startswith(EXACT)
        if payload:
            (raw,) = payload
            # Old projections may have dropped a link label or split a numbered
            # heading from its nested text. Recheck both in the storage encoding.
            # A previous reader also admitted section titles and overview
            # bullets as news. Recheck the retained receipt without reimporting.
            section = isinstance(raw, bytes) and heading in raw and count in raw
            plain = not section and (
                sequence or (exact and isinstance(raw, bytes) and b"]" not in raw and bold not in raw)
            )
            if not plain:
                proofs = index(owner, raw, stamp, received, encoding)
        if sequence and plain:
            return ""
        if exact and plain:
            return True
        if proofs is None:
            return None  # COALESCE will fetch the body of this candidate.
        identity = _proof(key, title, excerpt, url, channel)
        if sequence:
            position = proofs.get(identity)
            return f"0.{entry}.{position:08d}." if position else ""
        return identity in proofs

    return read
