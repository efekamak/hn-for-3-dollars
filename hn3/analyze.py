"""Turn per-comment answers into yearly numbers, with uncertainty.

Shares are means of probabilities, not counts of top labels. If Jev's probabilities are
calibrated, the mean probability of "crypto" over a year is an unbiased estimate of the share
of that year's comments about crypto; counting how often "crypto" wins would undercount
topics that are often second choice. Both are reported, so the difference is visible.

Intervals come from a cluster bootstrap: whole sampling windows are resampled within each
year, because comments in one window come from the same threads and are not independent.
"""

import json
from collections import defaultdict
from pathlib import Path

import numpy as np

from hn3.questions import SENTIMENT_LEVELS, TOPICS
from hn3.run import PRICE_PER_MTOK, PRIOR_TOKENS, read_answers

OUT = Path("docs/data.json")
TEMPLATE = Path("docs/template.html")
PAGE = Path("docs/index.html")
RUN_LOG = Path("data/run.json")  # wall time of the main run, written by hand from the runner's output
FINDINGS = Path("docs/findings.json")  # the sentences under each chart, written after reading the numbers
BOOT = 300
LEVELS = np.arange(len(SENTIMENT_LEVELS))


def yearly(rows: list[dict], seed: int = 0) -> dict:
    rng = np.random.default_rng(seed)
    by_year: dict[int, list[dict]] = defaultdict(list)
    for r in rows:
        by_year[r["year"]].append(r)

    years = {}
    for year in sorted(by_year):
        group = by_year[year]
        topic = np.array([r["topic"] for r in group])  # (n, topics)
        sent = np.array([r["sent"] for r in group]) @ LEVELS  # expected sentiment level per comment
        snark = np.array([r["snark"] for r in group])
        subst = np.array([r["subst"] for r in group])
        windows = np.array([r["window"] for r in group])
        ids, inverse = np.unique(windows, return_inverse=True)

        def stats(idx: np.ndarray) -> np.ndarray:
            t = topic[idx]
            weight = t.sum(axis=0)
            per_topic_sent = (t * sent[idx, None]).sum(axis=0) / np.maximum(weight, 1e-9)
            return np.concatenate([t.mean(axis=0), per_topic_sent, [sent[idx].mean(), snark[idx].mean(), subst[idx].mean()]])

        point = stats(np.arange(len(group)))
        members = [np.flatnonzero(inverse == k) for k in range(len(ids))]
        boot = np.array([stats(np.concatenate([members[k] for k in rng.integers(0, len(ids), len(ids))])) for _ in range(BOOT)])
        lo, hi = np.percentile(boot, [5, 95], axis=0)

        k = len(TOPICS)

        def pack(i: int) -> list[float]:
            return [round(float(point[i]), 4), round(float(lo[i]), 4), round(float(hi[i]), 4)]

        top = topic.argmax(axis=1)
        years[year] = {
            "n": len(group),
            "windows": len(ids),
            "topic_share": {name: pack(j) for j, name in enumerate(TOPICS)},
            "topic_argmax_share": {name: round(float((top == j).mean()), 4) for j, name in enumerate(TOPICS)},
            "topic_sentiment": {name: pack(k + j) for j, name in enumerate(TOPICS)},
            "sentiment": pack(2 * k),
            "snark": pack(2 * k + 1),
            "substantive": pack(2 * k + 2),
        }
    return years


def main() -> None:
    rows = read_answers()
    # The bill counts everything, including test calls made outside the runner.
    tokens = sum(r["in"] for r in rows) + PRIOR_TOKENS
    ms = np.array([r["ms"] for r in rows])
    data = {
        "meta": {
            "comments": len(rows),
            "input_tokens": tokens,
            "cost_usd": round(tokens * PRICE_PER_MTOK / 1_000_000, 4),
            "price_per_mtok": PRICE_PER_MTOK,
            # Median, because comments asked twice (first snark wording, then the new one) carry both calls.
            "tokens_per_comment_median": int(np.median([r["in"] for r in rows])) if rows else None,
            "models": sorted({r["model"] for r in rows}),
            "latency_ms_p50": int(np.percentile(ms, 50)) if len(ms) else None,
            "latency_ms_p95": int(np.percentile(ms, 95)) if len(ms) else None,
            "topics": TOPICS,
            "sentiment_levels": SENTIMENT_LEVELS,
        },
        "years": yearly(rows),
    }
    if RUN_LOG.exists():
        run = json.loads(RUN_LOG.read_text())
        data["meta"]["wall_seconds"] = run["seconds"]
        data["meta"]["calls_per_second"] = round(run["calls"] / run["seconds"], 1)
    validation = Path("data/validation/results.json")
    if validation.exists():
        data["validation"] = json.loads(validation.read_text())
    if FINDINGS.exists():
        data["findings"] = json.loads(FINDINGS.read_text())
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(data, indent=1))
    # One self-contained page: the data is embedded, so it works from a file, Pages or anywhere.
    embedded = json.dumps(data, separators=(",", ":")).replace("</", "<\\/")
    PAGE.write_text(TEMPLATE.read_text().replace("__DATA__", embedded))
    print(f"wrote {OUT} and {PAGE}: {len(rows)} comments, {len(data['years'])} years, ${data['meta']['cost_usd']}")


if __name__ == "__main__":
    main()
