"""
dropins/advanced-cache.example.py – Optional full-page cache drop-in for PyServer.

To enable anonymous full-page caching:
  1. Copy this file to dropins/advanced-cache.py
  2. Optionally set PAGE_CACHE_TTL=60 in .env (seconds)
"""

from __future__ import annotations

import os


def get_page_cache_ttl() -> int:
    try:
        return max(0, int(os.environ.get("PAGE_CACHE_TTL", "60")))
    except ValueError:
        return 60
