# Twenty years of Hacker News, read by Jev, for $3

How has Hacker News changed since 2007? What does it talk about, how does it feel about AI,
crypto or Rust, and is it really getting more snarky?

This project answers those questions by having [Jev](https://typesafe.ai), TypeSafe AI's
decision model, read a random sample of comments from every year of Hacker News. The rule is a
hard budget: **everything, including tests, has to fit in $3.02 of API credit.**

> Status: work in progress. The sample is drawn and the pipeline works; the full run and the
> site are next.

## Why Jev

Jev does not write text. You ask it typed questions and it returns probabilities:

| Question | Kind | Answer |
|---|---|---|
| Main topic (10 options) | `choice` | a probability for each topic |
| Attitude toward what is discussed | `score`, 0–4 | a probability for each level |
| Dismissive, sarcastic or condescending? | `noul` | probability of yes |
| Adds information or an argument? | `noul` | probability of yes |

All four questions are answered in one call per comment, in about a tenth of a second,
for about 700 input tokens. At $0.042 per million input tokens (output is free), that is
**about 34,000 comments per dollar**.

## Method

- **Sample.** Each year is split into equal time windows; windows are drawn at random and
  every comment in a drawn window is kept, so every comment of a year has the same chance of
  being included. Comment text comes from the public [HN Algolia API](https://hn.algolia.com/api).
  Jev sees the thread title and the comment, never the author, and authors are not stored.
- **Ask.** [`hn3/questions.py`](hn3/questions.py) holds the exact questions.
  [`hn3/run.py`](hn3/run.py) asks them with the official Python SDK. It saves each answer as soon
  as it arrives, can resume after a stop, and never starts a call that could push total spend past
  the cap.
- **Measure.** Yearly shares are *means of probabilities*, not counts of top labels: with
  calibrated probabilities that is an unbiased estimate of a share, while counting winners
  undercounts topics that are often a close second. Intervals come from a cluster bootstrap over
  sampling windows. See [`hn3/analyze.py`](hn3/analyze.py).

## Budget

| Step | Comments | Cost |
|---|---|---|
| Probing the API (token overhead tests) | – | < $0.001 |
| Pilot | 100 | $0.003 |
| Main run | ~68,000 | ≤ $2.00 (hard cap) |
| Validation and demos | – | the rest |

## Reproduce

```bash
uv sync
uv run hn3 sample --per-year 5000      # free: public HN API
export TYPESAFE_API_KEY=...            # your key
uv run hn3 run --budget 2.00           # stops before crossing the cap
uv run hn3 analyze                     # writes docs/data.json
```

`data/answers.jsonl.gz` holds every answer (comment ids and probabilities, no text), so the
analysis can be checked without spending anything.
