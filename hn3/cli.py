import argparse
import asyncio
import gzip
import shutil
from datetime import datetime, timezone
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(prog="hn3", description="Twenty years of Hacker News, read by Jev, for $3.")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("sample", help="draw the random sample of comments from the HN API")
    p.add_argument("--per-year", type=int, default=5000)
    p.add_argument("--years", type=str, default=f"2007-{datetime.now(timezone.utc).year}")

    p = sub.add_parser("run", help="ask Jev about every sampled comment")
    p.add_argument("--limit", type=int, default=None, help="ask about at most this many comments")
    p.add_argument("--budget", type=float, default=2.00, help="hard cap on total spend so far, in USD")
    p.add_argument("--rps", type=float, default=15.0, help="calls started per second")
    p.add_argument("--concurrency", type=int, default=16)

    sub.add_parser("cost", help="show tokens and dollars spent so far")
    sub.add_parser("pack", help="write the committed, compressed copy of the answers")
    sub.add_parser("analyze", help="compute yearly numbers for the site")
    p = sub.add_parser("reask-snark", help="re-ask the revised snark question for older answers")
    p.add_argument("--budget", type=float, default=2.00)

    args = parser.parse_args()

    if args.command == "sample":
        from hn3.sample import sample

        lo, _, hi = args.years.partition("-")
        years = list(range(int(lo), int(hi or lo) + 1))
        asyncio.run(sample(years, args.per_year))
    elif args.command == "run":
        from hn3.run import run

        asyncio.run(run(args.limit, args.budget, args.rps, args.concurrency))
    elif args.command == "cost":
        from hn3.run import read_answers, spent_tokens, usd

        rows = read_answers()
        tokens = spent_tokens()
        print(f"{len(rows)} comments answered; {tokens:,} input tokens (incl. test allowance) = ${usd(tokens):.4f}")
        if rows:
            print(f"mean {sum(r['in'] for r in rows) / len(rows):.0f} input tokens per comment")
    elif args.command == "reask-snark":
        from hn3.reask import reask_snark

        asyncio.run(reask_snark(args.budget))
    elif args.command == "analyze":
        from hn3.analyze import main as analyze

        analyze()
    elif args.command == "pack":
        from hn3.run import ANSWERS

        target = Path("data/answers.jsonl.gz")
        with ANSWERS.open("rb") as src, gzip.open(target, "wb", compresslevel=9) as dst:
            shutil.copyfileobj(src, dst)
        print(f"wrote {target} ({target.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
