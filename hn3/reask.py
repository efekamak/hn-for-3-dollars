"""Re-ask one changed question for comments answered under an older question version.

The other answers in those records stay as they were; the extra input tokens are added to the
record's token count, so cost accounting stays complete.
"""

import asyncio
import json

from typesafe_sdk import AsyncTypeSafeClient, RetryPolicy

from hn3.questions import MODEL, QUESTION_VERSION, QUESTIONS, state_for
from hn3.run import ANSWERS, read_answers, spent_tokens, usd
from hn3.sample import load

ESTIMATED_TOKENS = 500


async def reask_snark(budget_usd: float, concurrency: int = 16) -> None:
    rows = read_answers()
    stale = [r for r in rows if r.get("qv", 1) < QUESTION_VERSION]
    estimate = usd(spent_tokens() + len(stale) * ESTIMATED_TOKENS)
    print(f"{len(stale)} records to update; spend would reach about ${estimate:.4f} of ${budget_usd:.2f}")
    if estimate > budget_usd:
        raise SystemExit("Over budget; not starting.")
    text = {c["id"]: c for c in load()}
    sem = asyncio.Semaphore(concurrency)
    async with AsyncTypeSafeClient(retry=RetryPolicy(max_retries=4)) as client:

        async def ask(row: dict) -> None:
            async with sem:
                r = await client.system_one(state=state_for(text[row["id"]]), questions={"snark": QUESTIONS["snark"]}, model=MODEL)
                await asyncio.sleep(1 / 15 * concurrency)  # stays near 15 calls per second
            row["snark"] = round(r.nouls["snark"].noul, 4)
            row["in"] += r.usage.input_tokens
            row["qv"] = QUESTION_VERSION

        results = await asyncio.gather(*(ask(r) for r in stale), return_exceptions=True)
    failed = sum(isinstance(x, Exception) for x in results)
    tmp = ANSWERS.with_suffix(".tmp")
    tmp.write_text("".join(json.dumps(r) + "\n" for r in rows if r.get("qv", 1) == QUESTION_VERSION))
    tmp.replace(ANSWERS)  # records whose re-ask failed are dropped and get asked again in full later
    print(f"updated {len(stale) - failed}, failed {failed}; spent ${usd(spent_tokens()):.4f}")
