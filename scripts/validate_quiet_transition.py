"""Replicate the locked strict-neutral transition rule on 2018–2021."""

import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
import csv
from datetime import date, datetime, timezone
import hashlib
import json
from pathlib import Path

from backtest_quiet_anchor import FX_CURRENCIES, read_calendar, read_policy_rates
from backtest_quiet_calendar import PAIRS, make_weeks, score_weeks, weekly_calendar, write_rows
from backtest_quiet_transition import build_candidates, compare_rows, evaluate_pair, source_releases

PRICE_START = date(2018, 1, 1)
FIRST_MONDAY = date(2018, 1, 8)
LAST_FRIDAY = date(2021, 12, 31)
COST_CASES = ("strict_neutral", "strict_neutral_high_cost")
COHORTS = {
    "2014-2017": (date(2014, 1, 1), date(2014, 1, 6), date(2017, 12, 29)),
    "2018-2021": (PRICE_START, FIRST_MONDAY, LAST_FRIDAY),
}


def assess(comparison):
    quiet = comparison["driver_quiet"]["portfolio"]
    difference = comparison["quiet_filter_minus_all"]
    interval = difference["inference"]["ci95"] if difference["inference"] else None
    return {
        "positive_net": quiet["total_r"] > 0,
        "incremental_mean_r": difference["mean_r"],
        "incremental_ci_excludes_zero_above": interval is not None and interval[0] > 0,
        "enough_trades_for_planned_read": quiet["n"] >= 30,
    }


def read_replication_audit(path):
    with path.open(encoding="utf-8", newline="") as source:
        for row in csv.DictReader(source):
            if row["variant"] not in COST_CASES:
                raise ValueError(f"Unknown validation cost case in {path}")
            row["week"] = date.fromisoformat(row["week"])
            for field in ("driver_high", "opponent_high", "driver_direction", "driver_families"):
                row[field] = int(row[field])
            for field in ("driver_strength", "net_r", "signed_week_pct"):
                row[field] = float(row[field]) if row[field] else None
            for field in ("stopped", "stop_then_recovered"):
                row[field] = row[field] == "True"
            row["entry_utc"] = datetime.fromisoformat(row["entry_utc"]) if row["entry_utc"] else None
            yield row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Price, historical Forex Factory, and BIS caches")
    parser.add_argument("macro_snapshot", type=Path, help="Normalized TradingView releases through the cohort end")
    parser.add_argument("output", type=Path)
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--cohort", choices=COHORTS, default="2018-2021")
    parser.add_argument("--rates", type=Path, help="Override the local historical funding-rate file")
    parser.add_argument("--pool-with", type=Path, help="Audit CSV from the other historical cohort")
    args = parser.parse_args()
    price_start, first_monday, last_friday = COHORTS[args.cohort]
    macro = json.loads(args.macro_snapshot.read_text(encoding="utf-8"))
    latest = datetime.fromtimestamp(max(row["time_ms"] for row in macro) / 1000, timezone.utc).date()
    if not date(last_friday.year, 12, 20) <= latest <= date(last_friday.year, 12, 31):
        raise ValueError("Macro history must reach the last December and exclude later release years")
    calendar = args.source / "ff-hanover.csv"
    policy_path = args.rates or (args.source / "bis-rates-replication.csv")
    events = read_calendar(calendar)
    weeks = list(make_weeks(last_friday, first_monday))
    high, counts = weekly_calendar(events, weeks)
    rates = read_policy_rates(policy_path)
    if any(days[0] > price_start or days[-1] < date(last_friday.year, 12, 24)
           for days, _ in rates.values()):
        raise ValueError(f"Missing historical financing coverage for {args.cohort}")
    scores = score_weeks(args.macro_snapshot, weeks, rates)
    releases = source_releases(args.macro_snapshot, events)
    candidates = build_candidates(weeks, scores, releases, counts, {})
    (args.source / "h1").mkdir(exist_ok=True)
    rows = []
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        pending = []
        for pair in PAIRS:
            locked = [row for row in candidates[pair] if row["variant"] == "strict_neutral"]
            paired_costs = locked + [{**row, "variant": "strict_neutral_high_cost"} for row in locked]
            pending.append(pool.submit(evaluate_pair, pair, args.source, paired_costs, rates, high,
                                       None, price_start, last_friday))
        for pair, task in zip(PAIRS, pending):
            evaluated = task.result()
            rows.extend(evaluated)
            print(f"{pair}: {len(evaluated) // 2} opportunities", flush=True)
    rows.sort(key=lambda row: (row["week"], row["variant"], row["pair"]))
    if not rows:
        raise ValueError("The locked rule produced no candidates")
    args.output.mkdir(parents=True, exist_ok=True)
    write_rows(args.output / "replication_audit.csv", rows, list(rows[0]))
    middle_year = price_start.year + 2
    splits = {
        "all": rows,
        f"{price_start.year}–{middle_year - 1}": [row for row in rows if row["week"].year < middle_year],
        f"{middle_year}–{last_friday.year}": [row for row in rows if row["week"].year >= middle_year],
    }
    results = {window: {case: compare_rows([row for row in values if row["variant"] == case])
                        for case in COST_CASES} for window, values in splits.items()}
    report = {
        "start": first_monday.isoformat(), "end": last_friday.isoformat(),
        "weeks": len(weeks), "pairs": len(PAIRS),
        "hashes": {path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                   for path in (args.macro_snapshot, calendar, policy_path)},
        "macro_currency_weeks": Counter(currency for week in scores for currency in FX_CURRENCIES
                                        if scores[week][currency]["data"] is not None),
        "candidate_count": len(rows) // 2,
        "driver_counts_quiet": Counter(row["driver"] for row in rows if row["variant"] == "strict_neutral"
                                      and not row["driver_high"]),
        "results": results,
        "verification": {case: assess(results["all"][case]) for case in COST_CASES},
        "leave_one_driver_out": {
            currency: compare_rows([row for row in rows if row["variant"] == "strict_neutral"
                                    and row["driver"] != currency])["quiet_filter_minus_all"]
            for currency in sorted(FX_CURRENCIES)
        },
    }
    if args.pool_with:
        other = list(read_replication_audit(args.pool_with))
        if not other or any(first_monday <= row["week"] <= last_friday for row in other):
            raise ValueError("Expected a nonempty audit from a disjoint earlier or later cohort")
        pool = rows + other
        report["pooled"] = {
            "candidate_count": len(pool) // 2,
            "other_audit_sha256": hashlib.sha256(args.pool_with.read_bytes()).hexdigest(),
            "results": {case: compare_rows([row for row in pool if row["variant"] == case])
                        for case in COST_CASES},
        }
    (args.output / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
