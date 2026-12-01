"""Test fresh macro drivers from the last trading week into the next FX week."""

import argparse
from bisect import bisect_left
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
import csv
from dataclasses import dataclass
from datetime import date, datetime
import json
import math
from pathlib import Path
import re
import statistics
import subprocess

from backtest_quiet_anchor import (
    START as PRICE_START,
    DAY, HOUR, HOLDOUT, UTC, advance_sessions, daily_atr,
    infer, read_calendar, read_policy_rates, settlement, summary, surprise,
)
from backtest_quiet_calendar import (
    LAST_DAY, PAIRS, cached_bids, make_weeks, market_time, near_release, percentage,
    score_weeks, technical_signals, trade_path, weekly_calendar, write_rows,
)

RATE_NAMES = {
    "USD": "Federal Funds Rate", "EUR": "Main Refinancing Rate", "GBP": "Official Bank Rate",
    "AUD": "Cash Rate", "NZD": "Official Cash Rate", "CAD": "Overnight Rate",
    "CHF": "SNB Policy Rate", "JPY": "BOJ Policy Rate",
}
VARIANTS = ("last_three_sessions", "full_prior_week", "prior_basket_confirmed", "higher_cost",
            "strict_neutral", "prior_basket_confirmed_high_cost", "after_release_confirmed",
            "strict_neutral_after_release")
RELATIONS = ("neutral", "clear_opposite")
POINT_RATE = re.compile(r"[+-]?(?:\d+(?:\.\d+)?|\.\d+)%")
NORMALIZE = r"""
const fs = require('node:fs');
const { standardizeMacroHistory } = require(process.argv[1]);
const rows = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const fields = standardizeMacroHistory(rows)
  .filter(row => Number.isFinite(row.standardized_surprise)
    && !/^(final|revised|revision)\b/i.test(row.title))
  .map(row => [row.time_ms, row.currency, row.family, row.title, row.standardized_surprise]);
process.stdout.write(JSON.stringify(fields));
"""


@dataclass(frozen=True)
class Release:
    at: datetime
    currency: str
    family: str
    title: str
    score: float


@dataclass(frozen=True)
class Driver:
    direction: int
    strength: float
    families: int
    last_release: datetime
    titles: tuple


def source_releases(path, calendar):
    module = Path(__file__).resolve().parents[1] / "api" / "_macro_surprise.js"
    result = subprocess.run(["node", "-e", NORMALIZE, str(module), str(path)], check=True,
                            capture_output=True, text=True, encoding="utf-8")
    releases = [Release(datetime.fromtimestamp(ms / 1000, UTC), currency, family, title, value)
                for ms, currency, family, title, value in json.loads(result.stdout)]
    for event in calendar:
        if (event.impact != "H" or RATE_NAMES.get(event.currency) != event.title
                or not all(POINT_RATE.fullmatch(value) for value in (event.actual, event.forecast))):
            continue
        difference = surprise(event, "%")
        if difference is not None and abs(difference) >= .125:
            releases.append(Release(event.at, event.currency, "policy_rate", event.title, 8 * float(difference)))
    return sorted(releases, key=lambda row: row.at)


def clear_driver(releases):
    material = [row for row in releases if abs(row.score) >= .75]
    signs = {(row.score > 0) - (row.score < 0) for row in material}
    if len(signs) != 1:
        return None
    families = {row.family for row in material}
    strength = max(abs(row.score) for row in material)
    explicit_rate = "policy_rate" in families
    if strength < 1.5 and len(families) < 2 and not explicit_rate:
        return None
    return Driver(signs.pop(), strength, len(families), max(row.at for row in material),
                  tuple(dict.fromkeys(row.title for row in material)))


def opponent_relation(score, opponent, direction):
    if opponent is not None:
        return "clear_opposite" if opponent.direction == -direction else None
    if score is None:
        return None
    if abs(score) <= .15:
        return "neutral"
    if score * direction <= -.30:
        return "clear_opposite"
    return None


def is_strictly_neutral(opponent_scores):
    return all(opponent_scores[key] is not None and abs(opponent_scores[key]) <= .15
               for key in ("growth", "inflation"))


def basket_moves(path):
    with path.open(encoding="utf-8", newline="") as source:
        return {(date.fromisoformat(row["week_from"]), row["currency"]): float(row["basket_move_pct"])
                for row in csv.DictReader(source) if row["basket_move_pct"]}


def build_candidates(weeks, scores, releases, counts, basket):
    times = [row.at for row in releases]
    candidates = defaultdict(list)
    for week in weeks:
        prior_monday = week - 7 * DAY
        current_open = settlement(week - DAY)
        prior_close = settlement(prior_monday + 4 * DAY)
        for variant in ("last_three_sessions", "full_prior_week", "prior_basket_confirmed"):
            start = settlement(prior_monday - DAY if variant == "full_prior_week" else prior_monday + DAY)
            prior = defaultdict(list)
            for row in releases[bisect_left(times, start):bisect_left(times, prior_close)]:
                prior[row.currency].append(row)
            drivers = {currency: clear_driver(rows) for currency, rows in prior.items()}
            for pair in PAIRS:
                base, quote = pair[:3], pair[3:]
                choices = []
                for source, rival in ((base, quote), (quote, base)):
                    driver = drivers.get(source)
                    if driver is None:
                        continue
                    rival_score = scores[week][rival]["data"]
                    relation = opponent_relation(rival_score, drivers.get(rival), driver.direction)
                    if relation is None:
                        continue
                    previous_move = basket.get((prior_monday, source))
                    if variant == "prior_basket_confirmed" and (
                        previous_move is None or previous_move * driver.direction < .25
                    ):
                        continue
                    choices.append((driver, source, rival, relation, rival_score, previous_move))
                if not choices:
                    continue
                driver, source, rival, relation, rival_score, previous_move = min(
                    choices, key=lambda row: (-row[0].strength, -row[0].families,
                                              -row[0].last_release.timestamp(), row[1]))
                assert start <= driver.last_release < prior_close < current_open
                row = {
                    "week": week, "pair": pair, "driver": source, "opponent": rival, "opponent_type": relation,
                    "driver_direction": driver.direction, "trade_direction": driver.direction if source == base else -driver.direction,
                    "driver_high": counts.get((week, source), {}).get("H", 0),
                    "opponent_high": counts.get((week, rival), {}).get("H", 0),
                    "driver_strength": driver.strength, "driver_families": driver.families,
                    "previous_week_basket_pct": previous_move, "opponent_macro_score": rival_score,
                    "opponent_growth_score": scores[week][rival]["growth"],
                    "opponent_inflation_score": scores[week][rival]["inflation"],
                    "last_driver_release_utc": driver.last_release.isoformat(),
                    "driver_releases": " | ".join(driver.titles), "variant": variant,
                }
                candidates[pair].append(row)
                if variant == "last_three_sessions":
                    candidates[pair].append({**row, "variant": "higher_cost"})
                    if relation == "neutral" and is_strictly_neutral(scores[week][rival]):
                        candidates[pair].append({**row, "variant": "strict_neutral"})
                elif variant == "prior_basket_confirmed":
                    candidates[pair].append({**row, "variant": "prior_basket_confirmed_high_cost"})
    return candidates


def evaluate_pair(pair, source, candidates, rates, high, weekly_prices, first_day=PRICE_START, last_day=LAST_DAY):
    bids = cached_bids(source / "histdata", source / "h1", pair, last_day, first_day)
    hours = sorted(bids)
    funded = {at: (bar, bar) for at, bar in bids.items()}
    atr = daily_atr(funded)
    atr_days = sorted(atr)
    technical = technical_signals(bids, hours)
    releases = sorted(high[pair[:3]] + high[pair[3:]])
    results = []
    for sample in candidates:
        week = sample["week"]
        direction = sample["trade_direction"]
        if weekly_prices is None:
            opened, closed = market_time(week, 8), settlement(week + 4 * DAY) - HOUR
            raw_return = (100 * math.log(bids[closed][3] / bids[opened][0])
                          if opened in bids and closed in bids else None)
        else:
            raw_return = weekly_prices.get((week, pair))
        output = {**sample, "signed_week_pct": None if raw_return is None else raw_return * direction,
                  "entry_utc": None, "net_r": None, "adverse_first_4h_r": None,
                  "stopped": None, "stop_then_recovered": None}
        for day in (week, week + DAY):
            entry = market_time(day, 8)
            h4_close = entry - entry.hour % 4 * HOUR
            index = bisect_left(atr_days, day)
            if (not index or entry not in bids or near_release(releases, entry)
                    or technical.get(h4_close, {}).get("trend") != direction):
                continue
            expiry = settlement(advance_sessions(day, 1))
            cost = 2 if sample["variant"] in ("higher_cost", "prior_basket_confirmed_high_cost",
                                               "strict_neutral_high_cost") else 1
            path = trade_path(pair, bids, hours, funded, entry, expiry, direction, atr[atr_days[index - 1]], rates, cost)
            if path is not None:
                net, adverse, stopped, recovered = path
                output.update(entry_utc=entry, net_r=net, adverse_first_4h_r=adverse,
                              stopped=stopped, stop_then_recovered=recovered)
                break
        results.append(output)
    return results


def tabulate(rows):
    moves = [row["signed_week_pct"] for row in rows if row["signed_week_pct"] is not None]
    orders = [row for row in rows if row["net_r"] is not None]
    portfolio = {}
    for row in orders:
        week = row["week"]
        priority = (row["entry_utc"], -row["driver_strength"], -row["driver_families"], row["pair"])
        if week not in portfolio or priority < portfolio[week][0]:
            portfolio[week] = priority, row
    trades = [item[1] for _, item in sorted(portfolio.items())]
    return {
        "pair_weeks": len(moves), "driver_weeks": len({(row["driver"], row["week"]) for row in rows}),
        "distinct_weeks": len({row["week"] for row in rows}), "followed": sum(value > 0 for value in moves),
        "direction_agreement": percentage([value > 0 for value in moves]),
        "mean_signed_week_pct": percentage(moves), "setup_count": len(orders),
        "portfolio": {**summary([row["net_r"] for row in trades]),
                      "stop_rate": percentage([row["stopped"] for row in trades]),
                      "recovery_rate": percentage([row["stop_then_recovered"] for row in trades])},
    }, {row["week"]: row["net_r"] for row in trades}


def adjusted_direction(rows):
    cohorts = defaultdict(lambda: ([], []))
    for row in rows:
        if row["signed_week_pct"] is not None:
            key = row["pair"], row["driver"], row["driver_direction"], row["week"].year
            cohorts[key][row["driver_high"] == 0].append(row["signed_week_pct"])
    matched = [(min(len(busy), len(quiet)), quiet, busy) for busy, quiet in cohorts.values() if busy and quiet]
    count = sum(weight for weight, _, _ in matched)
    return {
        "cohorts": len(matched), "weight": count,
        "quiet_minus_busy_pct": sum(weight * (statistics.mean(quiet) - statistics.mean(busy))
                                   for weight, quiet, busy in matched) / count if count else None,
    }


def compare_rows(rows):
    quiet, quiet_returns = tabulate([row for row in rows if row["driver_high"] == 0])
    busy, _ = tabulate([row for row in rows if row["driver_high"] > 0])
    all_schedules, all_returns = tabulate(rows)
    dated = [(week, quiet_returns.get(week, 0) - all_returns.get(week, 0))
             for week in sorted(set(quiet_returns) | set(all_returns))]
    return {
        "driver_quiet": quiet, "driver_busy": busy,
        "both_quiet": tabulate([row for row in rows if row["driver_high"] + row["opponent_high"] == 0])[0],
        "all_schedules": all_schedules, "matched_direction": adjusted_direction(rows),
        "quiet_filter_minus_all": {
            "weeks": len(dated), "changed_weeks": sum(value != 0 for _, value in dated),
            "mean_r": percentage([value for _, value in dated]), "inference": infer(dated),
        },
    }


def after_release_window(sample):
    released = datetime.fromisoformat(sample["last_driver_release_utc"])
    opened = released.replace(minute=0, second=0, microsecond=0)
    if opened < released:
        opened += HOUR
    last_bar = settlement(sample["week"] - 3 * DAY) - HOUR
    return opened, last_bar


def attach_after_release_baskets(rows, source):
    anchor_variants = {"last_three_sessions", "strict_neutral"}
    requirements = defaultdict(set)
    for row in rows:
        if row["variant"] in anchor_variants:
            opened, last_bar = after_release_window(row)
            if opened <= last_bar:
                requirements[row["driver"]].add((opened, last_bar))
    baskets = defaultdict(list)
    for pair in PAIRS:
        base, quote = pair[:3], pair[3:]
        if not requirements[base] and not requirements[quote]:
            continue
        bids = cached_bids(source / "histdata", source / "h1", pair, LAST_DAY)
        for currency, sign in ((base, 1), (quote, -1)):
            for opened, last_bar in requirements[currency]:
                if opened in bids and last_bar in bids:
                    baskets[currency, opened, last_bar].append(
                        sign * 100 * math.log(bids[last_bar][3] / bids[opened][0]))

    additions = []
    for row in rows:
        opened, last_bar = after_release_window(row)
        moves = baskets[row["driver"], opened, last_bar]
        move = statistics.mean(moves) if len(moves) == 7 else None
        row["post_release_basket_pct"] = move
        if row["variant"] in anchor_variants and move is not None and move * row["driver_direction"] >= .25:
            variant = ("after_release_confirmed" if row["variant"] == "last_three_sessions"
                       else "strict_neutral_after_release")
            additions.append({**row, "variant": variant})
    rows.extend(additions)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Folder with the earlier HistData, H1 cache, calendar and BIS data")
    parser.add_argument("macro_snapshot", type=Path)
    parser.add_argument("prior_study", type=Path, help="Folder with the earlier pair and currency week ledgers")
    parser.add_argument("output", type=Path)
    parser.add_argument("--workers", type=int, default=6)
    args = parser.parse_args()
    events = read_calendar(args.source / "ff-hanover.csv")
    calendar_weeks = list(make_weeks(LAST_DAY))
    high, counts = weekly_calendar(events, calendar_weeks)
    rates = read_policy_rates(args.source / "bis-rates.csv")
    weeks = [week for week in calendar_weeks if week >= date(2022, 1, 3)]
    scores = score_weeks(args.macro_snapshot, weeks, rates)
    releases = source_releases(args.macro_snapshot, events)
    basket = basket_moves(args.prior_study / "weeks_by_currency.csv")
    with (args.prior_study / "pair_week_returns.csv").open(encoding="utf-8", newline="") as source:
        price_rows = {(date.fromisoformat(row["week"]), row["pair"]): float(row["return_pct"])
                      for row in csv.DictReader(source)}
    candidates = build_candidates(weeks, scores, releases, counts, basket)
    rows = []
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        runs = [pool.submit(evaluate_pair, pair, args.source, candidates[pair], rates, high,
                            {key: val for key, val in price_rows.items() if key[1] == pair}) for pair in PAIRS]
        for run in runs:
            rows.extend(run.result())
    attach_after_release_baskets(rows, args.source)
    rows.sort(key=lambda row: (row["week"], row["variant"], row["pair"]))
    args.output.mkdir(parents=True, exist_ok=True)
    write_rows(args.output / "transition_audit.csv", rows, list(rows[0]))
    splits = {
        "earlier": [row for row in rows if row["week"] < HOLDOUT],
        "holdout": [row for row in rows if row["week"] >= HOLDOUT],
        "holdout_2025": [row for row in rows if HOLDOUT <= row["week"] < date(2026, 1, 1)],
        "holdout_2026": [row for row in rows if row["week"] >= date(2026, 1, 1)],
    }
    report = {
        "pairs": len(PAIRS), "candidate_rows": len(rows),
        "variant_counts": Counter(row["variant"] for row in rows),
        "sample": {split: {variant: {relation: compare_rows([
            row for row in values if row["variant"] == variant and row["opponent_type"] == relation
        ]) for relation in RELATIONS} for variant in VARIANTS} for split, values in splits.items()},
    }
    (args.output / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"{len(PAIRS)} pairs; {len(rows):,} candidates across variants", flush=True)


if __name__ == "__main__":
    main()
