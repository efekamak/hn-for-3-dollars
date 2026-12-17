"""Ask Jev the questions about every sampled comment, without ever exceeding the budget.

- Resumable: answers are appended to one JSONL file as they arrive, and a restart skips
  comments that already have an answer.
- Budgeted: spend is computed from the input tokens the API reports for each call (output
  tokens are free). The runner stops starting new calls before the next one could cross the
  cap, counting calls still in flight at their worst-case size.
- Order-safe: pending comments are shuffled across all years, so a run that stops early
  still covers every year in proportion.
"""

import asyncio
import json
import random
import time
from pathlib import Path

from typesafe_sdk import AsyncTypeSafeClient, RetryPolicy, TypeSafeAPIError

from hn3.questions import MODEL, QUESTION_VERSION, QUESTIONS, SENTIMENT_LEVELS, TOPICS, state_for
from hn3.sample import load

ANSWERS = Path("data/raw/answers.jsonl")
RUN_LOG = Path("data/run.json")
PRICE_PER_MTOK = 0.042  # USD per million input tokens; output tokens are free
PRIOR_TOKENS = 110_000  # test calls made outside this runner: token probes and the snark wording comparison
WORST_CASE_TOKENS = 1_500  # fixed overhead + questions + a 2,000-character comment, rounded up


def usd(tokens: int) -> float:
    return tokens * PRICE_PER_MTOK / 1_000_000


def read_answers() -> list[dict]:
    if not ANSWERS.exists():
        return []
    rows = []
    for line in ANSWERS.open():
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            pass  # a line cut off by a crash; that comment is simply asked again
    return rows


def spent_tokens() -> int:
    return PRIOR_TOKENS + sum(r["in"] for r in read_answers())


def compact(comment: dict, response, latency_ms: float) -> dict:
    topic = response.choices["topic"].probabilities
    sentiment = response.scores["sentiment"].probabilities
    return {
        "id": comment["id"],
        "year": comment["year"],
        "window": comment["window"],
        "model": response.model,
        "qv": QUESTION_VERSION,
        "in": response.usage.input_tokens,
        "ms": round(latency_ms),
        "topic": [round(topic[k], 4) for k in TOPICS],
        "sent": [round(sentiment[i], 4) for i in range(len(SENTIMENT_LEVELS))],
        "snark": round(response.nouls["snark"].noul, 4),
        "subst": round(response.nouls["substantive"].noul, 4),
    }


async def run(limit: int | None, budget_usd: float, rps: float, concurrency: int) -> None:
    ANSWERS.parent.mkdir(parents=True, exist_ok=True)
    done = {r["id"] for r in read_answers()}
    pending = [c for c in load() if c["id"] not in done]
    random.Random("hn3-order").shuffle(pending)
    if limit is not None:
        pending = pending[:limit]

    spent = spent_tokens()
    print(f"{len(done)} answered, {len(pending)} to ask; spent so far ${usd(spent):.4f} of ${budget_usd:.2f}")

    in_flight = 0
    failures = 0
    finished = 0
    started_at = time.monotonic()
    sem = asyncio.Semaphore(concurrency)
    stop = asyncio.Event()
    out = ANSWERS.open("a")

    async with AsyncTypeSafeClient(retry=RetryPolicy(max_retries=4)) as client:

        async def ask(comment: dict) -> None:
            nonlocal spent, in_flight, failures, finished
            t0 = time.monotonic()
            try:
                response = await client.system_one(state=state_for(comment), questions=QUESTIONS, model=MODEL)
            except TypeSafeAPIError as error:
                failures += 1
                print(f"  ! {comment['id']}: {type(error).__name__}: {str(error)[:160]}")
                if failures > 20 and failures > 0.05 * (finished + failures):
                    print("Too many failures; stopping.")
                    stop.set()
                return
            finally:
                in_flight -= 1
                sem.release()
            row = compact(comment, response, (time.monotonic() - t0) * 1000)
            spent += row["in"]
            finished += 1
            out.write(json.dumps(row) + "\n")
            out.flush()
            if finished % 500 == 0:
                rate = finished / (time.monotonic() - started_at)
                print(f"  {finished} done, {rate:.1f}/s, spent ${usd(spent):.4f}")

        tasks = []
        for comment in pending:
            await sem.acquire()
            # Stop before the calls already running plus this one could cross the cap.
            if stop.is_set() or usd(spent + (in_flight + 1) * WORST_CASE_TOKENS) > budget_usd:
                sem.release()
                print("Budget cap reached; not starting more calls.")
                break
            in_flight += 1
            tasks.append(asyncio.create_task(ask(comment)))
            await asyncio.sleep(1 / rps)
        await asyncio.gather(*tasks)

    out.close()
    elapsed = time.monotonic() - started_at
    print(f"Finished {finished} calls ({failures} failed) in {elapsed:.0f}s; total spent ${usd(spent):.4f}")
    if limit is None and finished:
        RUN_LOG.write_text(json.dumps({"calls": finished, "failures": failures, "seconds": round(elapsed)}) + "\n")
