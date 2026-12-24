"""OpenSSH KnownHostsCommand for the two optional, anonymous, time-limited test endpoints.

Published public fingerprints:
https://localhost.run/docs/security
https://pinggy.io/#faq
Verify provider changes against those sources before changing an entry. Never trust on first use.
"""

import base64
import hashlib
import sys

PUBLISHED = {
    ("localhost.run", "ssh-ed25519"): "pG6qrBxubYfWa1Zadu/V0NUgjEDiBds/7e2xzte/QNM",
    ("localhost.run", "ssh-rsa"): "FV8IMJ4IYjYUTnd6on7PqbRjaZf4c1EhhEBgeUdE94I",
    ("[free.pinggy.io]:443", "ssh-rsa"): "nFd5rfJMGuZXvfeRzJ/BtT3TfksAxTWMajcrHRcI7AM",
}


def known_host(reason, host, kind, raw):
    if reason != "HOSTNAME" or (host, kind) not in PUBLISHED:
        return ""
    try:
        public = base64.b64decode(raw, validate=True)
    except ValueError:
        return ""
    mark = base64.b64encode(hashlib.sha256(public).digest()).decode().rstrip("=")
    if mark != PUBLISHED[host, kind]:
        return ""
    return f"{host} {kind} {raw}"


if __name__ == "__main__" and len(sys.argv) == 5:
    line = known_host(*sys.argv[1:])
    if line:
        print(line)
