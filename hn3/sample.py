"""Draw a reproducible random sample of Hacker News comments for each year.

Method: each year is cut into fixed-length time windows, and windows are drawn at random
without replacement; every comment in a drawn window is kept. Because all windows in a year
have the same length, every comment of that year has the same chance of being sampled, so
yearly averages are unbiased. Comments in one window are correlated (same threads), so the
analysis resamples whole windows when it estimates uncertainty.

Data comes from the public HN Algolia API (hn.algolia.com). Authors are not stored.
"""

import asyncio
import html
import json
import random
import re
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

API = "https://hn.algolia.com/api/v1/search_by_date"
HN_START = int(datetime(2007, 2, 19, tzinfo=timezone.utc).timestamp())
MAX_CHARS = 2000  # longer comments are cut, which bounds the cost of any single call
TARGET_PER_WINDOW = 20  # mean comments per window: small clusters, few API calls

RAW_DIR = Path("data/raw")

_TAG = re.compile(r"<[^>]+>")


def clean(comment_html: str) -> str:
    text = comment_html.replace("<p>", "\n\n")
    text = _TAG.sub("", text)
    return html.unescape(text).strip()


def year_bounds(year: int, now: int) -> tuple[int, int]:
    start = int(datetime(year, 1, 1, tzinfo=timezone.utc).timestamp())
    end = int(datetime(year + 1, 1, 1, tzinfo=timezone.utc).timestamp())
    return max(start, HN_START), min(end, now)


async def _search(client: httpx.AsyncClient, lo: int, hi: int, hits: int) -> dict:
    params = {
        "tags": "comment",
        "numericFilters": f"created_at_i>={lo},created_at_i<{hi}",
        "hitsPerPage": hits,
        "attributesToRetrieve": "objectID,created_at_i,comment_text,story_id,parent_id,story_title",
        "attributesToHighlight": "",
    }
    for attempt in range(5):
        try:
            r = await client.get(API, params=params)
            if r.status_code == 429 or r.status_code >= 500:
                raise httpx.HTTPStatusError("retryable", request=r.request, response=r)
            r.raise_for_status()
            return r.json()
        except (httpx.TransportError, httpx.HTTPStatusError):
            if attempt == 4:
                raise
            await asyncio.sleep(2**attempt)
    raise AssertionError("unreachable")


async def sample_year(client: httpx.AsyncClient, year: int, target: int, now: int, concurrency: int) -> list[dict]:
    lo, hi = year_bounds(year, now)
    # The API's hit count for a whole year is a rough, capped estimate, so measure the
    # comment rate on random one-hour probes instead (small queries have exact counts).
    probe_rng = random.Random(f"hn3-probe-{year}")
    probes = [probe_rng.randrange(lo, hi - 3600) for _ in range(12)]
    counts = await asyncio.gather(*(_search(client, p, p + 3600, 0) for p in probes))
    rate = max(sum(c["nbHits"] for c in counts) / (12 * 3600), 1e-6)  # comments per second
    total = round(rate * (hi - lo))
    window = int(min(3600, max(60, TARGET_PER_WINDOW / rate)))
    slots = list(range((hi - lo) // window))
    random.Random(f"hn3-{year}").shuffle(slots)

    kept: list[dict] = []
    sem = asyncio.Semaphore(concurrency)

    async def fetch(slot: int) -> list[dict]:
        start = lo + slot * window
        async with sem:
            hits = (await _search(client, start, start + window, 1000))["hits"]
        if len(hits) == 1000:
            raise RuntimeError(f"{year} window {slot} hit the 1,000-result cap; use smaller windows")
        out = []
        for h in hits:
            text = clean(h.get("comment_text") or "")
            if not text:
                continue
            out.append(
                {
                    "id": int(h["objectID"]),
                    "t": h["created_at_i"],
                    "year": year,
                    "window": slot,
                    "story_id": h.get("story_id"),
                    "parent_id": h.get("parent_id"),
                    "story_title": h.get("story_title") or "",
                    "chars": len(text),
                    "text": text[:MAX_CHARS],
                }
            )
        return out

    # Fetch windows in batches, in shuffled order, until the target is reached.
    i = 0
    while len(kept) < target and i < len(slots):
        batch = slots[i : i + concurrency]
        i += len(batch)
        for rows in await asyncio.gather(*(fetch(s) for s in batch)):
            kept.extend(rows)
    return [{**c, "year_total": total, "window_seconds": window} for c in kept]


async def sample(years: list[int], per_year: int, concurrency: int = 6) -> None:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    now = int(time.time())
    async with httpx.AsyncClient(timeout=30) as client:
        for year in years:
            path = RAW_DIR / f"comments-{year}.jsonl"
            if path.exists():
                print(f"{year}: already sampled ({path})")
                continue
            rows = await sample_year(client, year, per_year, now, concurrency)
            tmp = path.with_suffix(".tmp")
            tmp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
            tmp.rename(path)
            windows = len({r["window"] for r in rows})
            print(f"{year}: {len(rows)} comments from {windows} windows of {rows[0]['window_seconds'] if rows else '?'}s "
                  f"(year total ~{rows[0]['year_total'] if rows else '?'})")


def load(years: list[int] | None = None) -> list[dict]:
    rows = []
    for path in sorted(RAW_DIR.glob("comments-*.jsonl")):
        year = int(path.stem.split("-")[1])
        if years is None or year in years:
            rows.extend(json.loads(line) for line in path.open())
    return rows
