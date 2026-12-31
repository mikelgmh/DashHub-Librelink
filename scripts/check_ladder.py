"""Fail if the remote LibreLinkUp version ladder looks stale or unreachable.

The ladder itself is maintained by the watchdog in
mikelgmh/libre-link-unofficial-api (llu-versions.json). This extension reads
it live at runtime; this script just makes sure that file stays fresh and
valid, so a silent stall there does not leave users with blocked logins.
"""

import json
import re
import sys
import urllib.request
from datetime import datetime, timezone

URLS = [
    "https://raw.githubusercontent.com/mikelgmh/libre-link-unofficial-api"
    "/main/llu-versions.json",
    "https://cdn.jsdelivr.net/gh/mikelgmh/libre-link-unofficial-api@main"
    "/llu-versions.json",
]
VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")
MAX_AGE_HOURS = 72


def fetch(url):
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as response:
        return json.load(response)


def main():
    data = None
    errors = []
    for url in URLS:
        try:
            data = fetch(url)
            break
        except Exception as exc:  # noqa: BLE001 - report all mirrors below
            errors.append(f"{url}: {exc}")
    if data is None:
        print("All mirrors failed:\n" + "\n".join(errors))
        return 1
    latest = data.get("latest") or ""
    if not VERSION_RE.match(latest):
        print(f"Latest version malformed: {latest!r}")
        return 1
    updated = (data.get("updatedAt") or "").replace("Z", "+00:00")
    try:
        stamp = datetime.fromisoformat(updated)
    except ValueError:
        print(f"updatedAt malformed: {updated!r}")
        return 1
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    age_hours = (datetime.now(timezone.utc) - stamp).total_seconds() / 3600
    print(f"latest={latest} updatedAt={updated} age={age_hours:.1f}h ladder={data.get('ladder')}")
    if age_hours > MAX_AGE_HOURS:
        print(f"Stale: ladder file is {age_hours:.0f}h old (limit {MAX_AGE_HOURS}h)")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
