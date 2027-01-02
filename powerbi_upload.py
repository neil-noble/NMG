"""Send the Power BI feed to its private Azure file: python powerbi_upload.py <feed.json>

POWERBI_BLOB_URL is the file's address including its write-only key, so neither it nor any part
of it is ever printed. A failure exits 1 with a warning; the workflow step is allowed to fail.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

WARN_DAYS = 30
TRIES = 3


def days_left(url, now=None):
    """Whole days until the key in the address expires, or None if it does not say."""
    expiry = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query).get("se")
    if not expiry:
        return None
    end = datetime.fromisoformat(expiry[0].replace("Z", "+00:00"))
    if end.tzinfo is None:
        end = end.replace(tzinfo=timezone.utc)
    return (end - (now or datetime.now(timezone.utc))).days


def upload(path, url, send=urllib.request.urlopen, wait=time.sleep):
    """Replace the file in one request, so a reader never sees half of it."""
    with open(path, "rb") as f:
        body = f.read()
    if not json.loads(body).get("tables"):
        raise ValueError("the feed has no tables")
    if urllib.parse.urlsplit(url).scheme != "https":
        raise ValueError("the address is not https")
    for attempt in range(1, TRIES + 1):
        request = urllib.request.Request(url, data=body, method="PUT", headers={
            "x-ms-blob-type": "BlockBlob", "Content-Type": "application/json"})
        try:
            with send(request, timeout=30):
                return len(body)
        except urllib.error.HTTPError as e:
            if e.code < 500 or attempt == TRIES:   # a refused key will not fix itself
                raise
        except OSError:
            if attempt == TRIES:
                raise
        wait(2 * attempt)


def main(argv=None, env=os.environ):
    path = (argv or sys.argv[1:])[0]
    url = env.get("POWERBI_BLOB_URL", "").strip()
    if not url:
        print("Power BI feed: no address set, nothing sent.")
        return 0
    try:
        left = days_left(url)
        if left is not None and left < WARN_DAYS:
            print(f"::warning::The Power BI upload key expires in {left} days - renew it.")
        size = upload(path, url)
    except Exception as e:  # the message could quote the address, so only its type and status show
        print(f"::warning::Power BI feed not sent ({type(e).__name__} {getattr(e, 'code', '')})")
        return 1
    print(f"Power BI feed sent ({size:,} bytes).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
