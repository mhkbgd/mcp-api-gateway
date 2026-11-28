"""Print a bearer token from the local mock issuer.

uv run python devtools/get_token.py --user alice --roles Weather.Reader
make token USER=bob ROLES=Pets.Reader
"""

from __future__ import annotations

import argparse
import os
import sys

import httpx


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--user", default="alice")
    ap.add_argument("--roles", default="", help="comma separated app roles, e.g. Pets.Reader,Weather.Reader")
    ap.add_argument("--groups", default="")
    ap.add_argument("--scope", default="mcp.access")
    ap.add_argument("--aud", default="mcp-gateway")
    ap.add_argument("--ttl", type=int, default=3600)
    ap.add_argument("--issuer", default=os.environ.get("MOCK_ISSUER_URL", "http://localhost:8080"))
    a = ap.parse_args()
    try:
        r = httpx.post(
            f"{a.issuer.rstrip('/')}/dev/mint",
            json={
                "user": a.user,
                "roles": a.roles,
                "groups": a.groups,
                "scope": a.scope,
                "aud": a.aud,
                "ttl": a.ttl,
            },
            timeout=5,
        )
        r.raise_for_status()
    except httpx.HTTPError as e:
        print(
            f"could not reach the mock issuer at {a.issuer} ({e}); start it with `make dev` or `make issuer`",
            file=sys.stderr,
        )
        return 1
    print(r.json()["access_token"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
