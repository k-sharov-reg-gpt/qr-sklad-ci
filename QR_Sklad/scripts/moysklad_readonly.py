#!/usr/bin/env python3
"""Read-only MySklad JSON API client for QR-Sklad catalog checks.

Required environment variable: MOYSKLAD_TOKEN
This module deliberately exposes GET-only operations. It never creates, updates,
or deletes MySklad entities.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Iterator

API_BASE = "https://api.moysklad.ru/api/remap/1.2"
PAGE_LIMIT = 1000


class MySkladAPIError(RuntimeError):
    pass


def _request(path: str) -> dict[str, Any]:
    token = os.environ.get("MOYSKLAD_TOKEN", "").strip()
    if not token:
        raise MySkladAPIError("MOYSKLAD_TOKEN environment variable is not set")
    url = API_BASE + path
    req = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/json;charset=utf-8",
            "Accept-Encoding": "gzip",
            "User-Agent": "QR-Sklad-MySklad-readonly/0.1",
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=45) as response:
            raw = response.read()
            if response.headers.get("Content-Encoding") == "gzip":
                import gzip
                raw = gzip.decompress(raw)
            return json.loads(raw.decode("utf-8"))
    except urllib.error.HTTPError as exc:
        # Never print request headers or token; show only status and safe response text.
        body = exc.read().decode("utf-8", errors="replace")[:1000]
        raise MySkladAPIError(f"MySklad API HTTP {exc.code}: {body}") from None
    except urllib.error.URLError as exc:
        raise MySkladAPIError(f"Connection error: {exc.reason}") from None


def iter_products() -> Iterator[dict[str, Any]]:
    """Yield product rows with pagination; API access is read-only."""
    offset = 0
    while True:
        query = urllib.parse.urlencode({"limit": PAGE_LIMIT, "offset": offset})
        result = _request(f"/entity/product?{query}")
        rows = result.get("rows", [])
        yield from rows
        if len(rows) < PAGE_LIMIT:
            break
        offset += len(rows)


def get_product(product_id: str) -> dict[str, Any]:
    """Fetch one product by MySklad entity UUID."""
    safe_id = urllib.parse.quote(product_id, safe="")
    return _request(f"/entity/product/{safe_id}")


def main() -> int:
    try:
        products = list(iter_products())
        print(json.dumps({
            "source": "MySklad JSON API",
            "mode": "read-only",
            "count": len(products),
            "products": products,
        }, ensure_ascii=False, indent=2))
        return 0
    except MySkladAPIError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
