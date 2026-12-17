"""Compare snark question wordings against the reference labels in data/validation/gold.json.

Costs about 60 calls per wording (well under a cent). Results are in data/validation/results.json.
"""
import asyncio, json
from typesafe_sdk import AsyncTypeSafeClient, Noul
from hn3.sample import load
from hn3.questions import state_for

items = json.load(open("data/validation/gold.json"))["items"]
ids = [it["id"] for it in items]
gold = {it["id"]: it["snark"] for it in items}
text = {c["id"]: c for c in load()}

VARIANTS = {
    "A_old": Noul(instructions="The comment is dismissive, sarcastic or condescending toward someone or something."),
    "B_tone_people": Noul(
        instructions="The comment uses sarcasm, mockery or a condescending tone toward people.",
        criteria={"true": "Sarcastic, mocking, condescending or contemptuous toward a person or group",
                  "false": "Sincere: neutral, friendly or plainly critical. Disagreeing with or criticizing a product or idea in plain words is not snark."}),
    "C_short": Noul(instructions="Is the comment sarcastic or condescending? Plain disagreement or criticism does not count."),
    "D_criteria": Noul(criteria={"true": "Sarcastic, mocking or condescending", "false": "Sincere: plain statements, questions, disagreement or criticism"}),
}

def auc(p, y):
    pos = [a for a, b in zip(p, y) if b]; neg = [a for a, b in zip(p, y) if not b]
    return sum((a > b) + 0.5 * (a == b) for a in pos for b in neg) / (len(pos) * len(neg))

async def main():
    async with AsyncTypeSafeClient() as client:
        sem = asyncio.Semaphore(12)
        async def ask(cid, q):
            async with sem:
                r = await client.system_one(state=state_for(text[cid]), questions={"s": q})
                return r.nouls["s"].noul, r.usage.input_tokens
        total = 0
        for name, q in VARIANTS.items():
            res = await asyncio.gather(*(ask(cid, q) for cid in ids))
            p = [r[0] for r in res]; y = [gold[c] for c in ids]
            total += sum(r[1] for r in res)
            brier = sum((a - b) ** 2 for a, b in zip(p, y)) / len(y)
            acc = sum((a > 0.5) == b for a, b in zip(p, y)) / len(y)
            print(f"{name:15s} AUC={auc(p,y):.3f} Brier={brier:.3f} acc@0.5={acc:.2f} mean_p={sum(p)/len(p):.2f} (gold rate {sum(y)/len(y):.2f}) tokens/call={sum(r[1] for r in res)/len(res):.0f}")
        print(f"spent {total} tokens = ${total*0.042/1e6:.4f}")
if __name__ == "__main__":
    asyncio.run(main())
