"""Test weekly quiet calendars and release windows on macro-aligned FX setups."""

import argparse
from bisect import bisect_left
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
import csv
from datetime import date, datetime, time, timedelta
import gzip
import hashlib
import json
import math
from pathlib import Path
import statistics
import subprocess
from zoneinfo import ZoneInfo

from backtest_quiet_anchor import (
    START as PRICE_START,
    DAY, FX_CURRENCIES, HOUR, HOLDOUT, NEW_YORK, UTC, advance_sessions, daily_atr,
    fill_exit, funding_cost, histdata_archives, infer, read_calendar, read_histdata, read_policy_rates, rollovers,
    settlement, summary,
)
from download_quiet_anchor_prices import PAIRS as USD_PAIRS

PAIRS = (*USD_PAIRS, "EURGBP", "EURAUD", "EURNZD", "EURCAD", "EURCHF", "EURJPY", "GBPAUD",
         "GBPNZD", "GBPCAD", "GBPCHF", "GBPJPY", "AUDNZD", "AUDCAD", "AUDCHF", "AUDJPY",
         "NZDCAD", "NZDCHF", "NZDJPY", "CADCHF", "CADJPY", "CHFJPY")
START = date(2020, 1, 6)
LAST_DAY = date(2026, 11, 6)
BUFFER = HOUR
SCENARIOS = {
    "primary": ("data", "trend", 8, 1, 1),
    "policy": ("policy", "trend", 8, 1, 1),
    "activity_only": ("growth", "trend", 8, 1, 1),
    "london": ("data", "trend", 3, 1, 1),
    "breakout": ("data", "breakout", 8, 1, 1),
    "three_sessions": ("data", "trend", 8, 3, 1),
    "higher_cost": ("data", "trend", 8, 1, 2),
    "policy_london_check": ("policy", "trend", 3, 1, 1),
    "policy_three_sessions_check": ("policy", "trend", 8, 3, 1),
    "policy_higher_cost_check": ("policy", "trend", 8, 1, 2),
}
RULES = ("unfiltered", "quiet_week", "release_buffer", "both_filters", "global_release_buffer")
JAKARTA = ZoneInfo("Asia/Jakarta")


def make_weeks(last_day, first_monday=START):
    week = first_monday
    while week + 4 * DAY <= last_day:
        yield week
        week += 7 * DAY


def score_weeks(path, weeks, rates):
    cutoffs = {week.isoformat(): settlement(week - DAY).isoformat() for week in weeks}
    ranker = Path(__file__).with_name("score_quiet_calendar_macro.cjs")
    result = subprocess.run(["node", ranker, path], input=json.dumps(cutoffs), text=True,
                            encoding="utf-8", capture_output=True, check=True)
    data = json.loads(result.stdout)
    scores = {}
    for week in weeks:
        week_key = week.isoformat()
        policy = {}
        cutoff = week - DAY
        for currency, (days, values) in rates.items():
            current = bisect_left(days, cutoff) - 1
            prior = bisect_left(days, cutoff - timedelta(days=90)) - 1
            if prior >= 0:
                policy[currency] = values[days[current]] - values[days[prior]]
        center = statistics.mean(policy.values()) if policy else 0
        scores[week] = {}
        for currency, snapshot in data[week_key].items():
            growth = snapshot["growth"]
            inflation = snapshot["inflation"]
            combined = (growth + inflation) / 2 if growth is not None and inflation is not None else None
            scores[week][currency] = {
                "data": combined, "growth": growth, "inflation": inflation,
                "policy": policy[currency] - center if currency in policy else None,
            }
    return scores


def macro_signal(base, quote, model):
    if base is None or quote is None:
        return 0
    difference = base - quote
    min_gap, neutral = (.25, .125) if model == "policy" else (.30, .15)
    if abs(difference) + 1e-10 < min_gap:
        return 0
    if min(base, quote) > neutral or max(base, quote) < -neutral:
        return 0
    return 1 if difference > 0 else -1


def weekly_calendar(events, weeks):
    high = defaultdict(list)
    counts = defaultdict(Counter)
    for event in events:
        day = event.at.astimezone(NEW_YORK).date()
        week = day - day.weekday() * DAY
        if event.at >= settlement(week + 4 * DAY):
            week += 7 * DAY
        # FX week opens on Sunday at 17:00 New York.
        if settlement(week - DAY) <= event.at < settlement(week + 4 * DAY):
            counts[week, event.currency][event.impact] += 1
        if event.impact == "H":
            high[event.currency].append(event.at)
    for currency in FX_CURRENCIES:
        if not high[currency]:
            raise ValueError(f"No High Impact releases for {currency}")
    monthly = {(event.at.year, event.at.month, event.currency) for event in events}
    for week in weeks:
        if not all((week.year, week.month, currency) in monthly for currency in FX_CURRENCIES):
            raise ValueError(f"Incomplete calendar coverage for {week}")
    return high, counts


def market_time(day, hour):
    return datetime.combine(day, time(hour), NEW_YORK).astimezone(UTC)


def near_release(event_times, entry):
    index = bisect_left(event_times, entry - BUFFER)
    return index < len(event_times) and event_times[index] <= entry + BUFFER


def cached_bids(root, cache, pair, last_day, first_day=PRICE_START):
    files = histdata_archives(root, pair, first_day, last_day)
    fingerprint = [(p.name, p.stat().st_size, p.stat().st_mtime_ns) for p in files]
    bounds = (last_day, fingerprint) if first_day == PRICE_START else (first_day, last_day, fingerprint)
    key = hashlib.sha256(repr(bounds).encode()).hexdigest()[:20]
    saved = cache / f"{pair}-{key}.csv.gz"
    if saved.exists():
        with gzip.open(saved, "rt", encoding="utf-8", newline="") as source:
            return {datetime.fromisoformat(at): tuple(map(float, fields))
                    for at, *fields in csv.reader(source)}
    quotes = read_histdata(root, pair, last_day, dict.fromkeys(range(24), 0), {}, first_day)
    bids = {at: bid for at, (bid, _) in quotes.items()}
    partial = saved.with_suffix(".part")
    with gzip.open(partial, "wt", encoding="utf-8", newline="") as target:
        csv.writer(target).writerows((at.isoformat(), *bar) for at, bar in sorted(bids.items()))
    partial.replace(saved)
    return bids


def technical_signals(bids, hours):
    h4 = {}
    for close in hours:
        if close.hour % 4:
            continue
        block = [bids.get(close - index * HOUR) for index in range(1, 5)]
        if all(block):
            h4[close] = (block[0][3], max(bar[1] for bar in block), min(bar[2] for bar in block))
    history = sorted(h4)
    signals = {}
    for index in range(6, len(history)):
        at = history[index]
        prior = [h4[time_key] for time_key in history[index - 6:index]]
        if at - history[index - 6] > timedelta(days=5):
            continue
        close = h4[at][0]
        mean = statistics.mean(bar[0] for bar in prior)
        trend = (close > mean) - (close < mean)
        breakout = (close > max(bar[1] for bar in prior)) - (close < min(bar[2] for bar in prior))
        signals[at] = {"trend": trend, "breakout": breakout}
    return signals


def executable(bid_bar, direction, spread):
    if direction > 0:
        return bid_bar
    return tuple(value + spread for value in bid_bar)


def settlement_quote(bids, hours, deadline, direction, spread):
    finish = bisect_left(hours, deadline)
    if finish and hours[finish - 1] == deadline - HOUR:
        at = hours[finish - 1]
        return at, executable(bids[at], direction, spread)[3]
    if finish < len(hours):
        at = hours[finish]
        return at, executable(bids[at], direction, spread)[0]
    return None


def trade_path(pair, bids, hours, funded_bars, entry_at, deadline, direction, atr, rates, cost):
    pip = .01 if pair.endswith("JPY") else .0001
    spread = (1 if pair in USD_PAIRS else 2) * pip * cost
    slip = .25 * pip * cost
    entry = direction * bids[entry_at][0] + (spread if direction > 0 else 0) + slip
    stop, target = entry - atr, entry + 1.5 * atr
    timed = settlement_quote(bids, hours, deadline, direction, spread)
    if timed is None:
        return None
    end_at, raw_end = timed
    end_price = direction * raw_end - slip
    exit_at, exit_price, reason = end_at, end_price, "time"
    start, end = bisect_left(hours, entry_at), bisect_left(hours, deadline)
    path = hours[start:end]
    for at in path:
        fill = fill_exit(executable(bids[at], direction, spread), direction, stop, target)
        if fill:
            exit_price, reason = fill
            if reason.startswith("stop"):
                exit_price -= slip
            exit_at = at
            break
    adverse = []
    for at in path:
        if at >= entry_at + 4 * HOUR:
            break
        _, high, low, _ = executable(bids[at], direction, spread)
        adverse.append(min(direction * high, direction * low))
    if not adverse:
        return None
    fee = .70 * pip
    financing = funding_cost(pair, direction, rollovers(pair, entry_at, exit_at),
                             funded_bars, hours, rates, cost)
    net = (exit_price - entry - fee - financing) / atr
    stopped = reason.startswith("stop")
    recovered = False
    if stopped:
        full_financing = funding_cost(pair, direction, rollovers(pair, entry_at, end_at),
                                     funded_bars, hours, rates, cost)
        recovered = end_price - entry - fee - full_financing > 0
    return net, max(0, entry - min(adverse)) / atr, stopped, recovered


def run_pair(pair, root, cache, last_day, scores, counts, high, rates):
    bids = cached_bids(root, cache, pair, last_day)
    hours = sorted(bids)
    if not hours or hours[0].date().year != 2020 or hours[-1].date() < last_day - DAY:
        raise ValueError(f"Incomplete historical price coverage for {pair}")
    funded_bars = {at: (bar, bar) for at, bar in bids.items()}
    atrs = daily_atr(funded_bars)
    atr_days = sorted(atrs)
    technical = technical_signals(bids, hours)
    base, quote = pair[:3], pair[3:]
    event_times = sorted(high[base] + high[quote])
    weekly_rows = []
    opportunities = defaultdict(list)
    for week, currencies in scores.items():
        close = settlement(week + 4 * DAY)
        opened = market_time(week, 8)
        finish = close - HOUR
        quiet = sum(counts.get((week, currency), {}).get("H", 0) == 0 for currency in (base, quote))
        biases = {model: macro_signal(currencies[base][model], currencies[quote][model], model)
                  for model in ("data", "growth", "policy")}
        if opened in bids and finish in bids:
            weekly_rows.append({
                "week": week, "pair": pair, "quiet_sides": quiet,
                "return_pct": 100 * math.log(bids[finish][3] / bids[opened][0]), **biases,
            })
        for day in (week + offset * DAY for offset in range(5)):
            atr_index = bisect_left(atr_days, day)
            if atr_index == 0:
                continue
            atr = atrs[atr_days[atr_index - 1]]
            for name, (model, setup, hour, hold, cost) in SCENARIOS.items():
                direction = biases[model]
                if not direction:
                    continue
                entry = market_time(day, hour)
                h4_close = entry - timedelta(hours=entry.hour % 4)
                if entry not in bids or technical.get(h4_close, {}).get(setup) != direction:
                    continue
                deadline = min(close, settlement(advance_sessions(day, hold)))
                if deadline <= entry:
                    continue
                path = trade_path(pair, bids, hours, funded_bars, entry, deadline, direction, atr, rates, cost)
                if path is None:
                    continue
                near = near_release(event_times, entry)
                net, adverse, stop, recovered = path
                opportunities[name].append({
                    "week": week, "pair": pair, "entry": entry, "direction": direction,
                    "macro_gap": abs(currencies[base][model] - currencies[quote][model]),
                    "quiet_sides": quiet, "near_release": near, "net_r": net,
                    "near_usd_release": near_release(high["USD"], entry),
                    "adverse_first_4h_r": adverse, "stopped": stop, "stop_then_recovered": recovered,
                })
    return pair, len(bids), weekly_rows, dict(opportunities)


def eligible(row, rule):
    if rule == "global_release_buffer":
        return not (row["near_release"] or row["near_usd_release"])
    quiet_needed = rule in ("quiet_week", "both_filters")
    buffer_needed = rule in ("release_buffer", "both_filters")
    return (not quiet_needed or row["quiet_sides"] > 0) and (not buffer_needed or not row["near_release"])


def percentage(values):
    return statistics.mean(values) if values else None


def execute_rules(rows, weeks):
    by_week = defaultdict(list)
    for row in rows:
        by_week[row["week"]].append(row)
    policy = {}
    base_series = {}
    for rule in RULES:
        trades = {}
        for week, candidates in sorted(by_week.items()):
            allowed = [row for row in candidates if eligible(row, rule)]
            if allowed:
                trades[week] = min(allowed, key=lambda row: (row["entry"], -row["macro_gap"], row["pair"]))
        traded = list(trades.values())
        return_series = {week: trades[week]["net_r"] if week in trades else 0 for week in weeks}
        record = summary([row["net_r"] for row in traded])
        record.update({
            "calendar_weeks": len(weeks), "opportunity_weeks": len(by_week),
            "mean_per_opportunity_week_r": sum(return_series.values()) / len(by_week) if by_week else None,
            "mean_adverse_first_4h_r": percentage([row["adverse_first_4h_r"] for row in traded]),
            "stop_rate": percentage([row["stopped"] for row in traded]),
            "stop_then_recover_rate": percentage([row["stop_then_recovered"] for row in traded]),
        })
        if rule == "unfiltered":
            base_series = return_series
        else:
            dated = [(week, return_series[week] - base_series[week]) for week in weeks if week in by_week]
            record["delta_vs_base"] = {
                "mean": percentage([value for _, value in dated]), "inference": infer(dated),
            }
        policy[rule] = record
    return policy


def directional_summary(rows, model):
    result = {}
    for quiet in range(3):
        signed = [row["return_pct"] * row[model] for row in rows
                  if row["quiet_sides"] == quiet and row[model]]
        result[str(quiet)] = {"n": len(signed), "direction_agreement": percentage([r > 0 for r in signed]),
                              "mean_signed_move_pct": percentage(signed)}
    # Adjust the contrast for different pair and calendar-year composition.
    cohorts = defaultdict(lambda: ([], []))
    for row in rows:
        if row[model]:
            cohort = cohorts[row["pair"], row["week"].year, row[model]]
            cohort[row["quiet_sides"] > 0].append(row["return_pct"] * row[model])
    weights = []
    differences = []
    for busy, quiet in cohorts.values():
        if busy and quiet:
            weights.append(min(len(busy), len(quiet)))
            differences.append(statistics.mean(quiet) - statistics.mean(busy))
    result["pair_year_direction_adjusted"] = {
        "cohorts": len(weights), "matched_weight": sum(weights),
        "quiet_minus_busy_pct": sum(w * d for w, d in zip(weights, differences)) / sum(weights) if weights else None,
    }
    return result


def release_diagnostics(rows):
    grouped = defaultdict(lambda: ([], []))
    for row in rows:
        key = row["pair"], row["entry"].year, row["entry"].weekday(), row["direction"]
        grouped[key][row["near_release"]].append(row)
    measures = ("net_r", "adverse_first_4h_r", "stopped", "stop_then_recovered")
    result = {}
    for near in (False, True):
        selection = [row for row in rows if row["near_release"] == near]
        result["near" if near else "away"] = {
            "n": len(selection), **{key: percentage([row[key] for row in selection]) for key in measures},
        }
    matched = [(min(len(away), len(near)), away, near) for away, near in grouped.values() if away and near]
    weight = sum(w for w, _, _ in matched)
    result["near_minus_away_adjusted"] = {
        "matched_weight": weight, "cohorts": len(matched),
        **{key: sum(w * (statistics.mean(row[key] for row in near) - statistics.mean(row[key] for row in away))
                    for w, away, near in matched) / weight if weight else None for key in measures},
    }
    return result


def make_weekly_rows(weeks, counts, scores, price_rows, pairs):
    currencies = sorted(FX_CURRENCIES)
    basket = defaultdict(list)
    for row in price_rows:
        pair, week = row["pair"], row["week"]
        basket[week, pair[:3]].append(row["return_pct"])
        basket[week, pair[3:]].append(-row["return_pct"])
    for week in weeks:
        for currency in currencies:
            movements = basket[week, currency]
            expected = sum(currency in (pair[:3], pair[3:]) for pair in pairs)
            if expected != 7 or len(movements) != expected:
                movements = []
            schedule = counts.get((week, currency), {})
            yield {
                "week_from": week, "week_to": week + 4 * DAY, "currency": currency,
                "market_open_wib": settlement(week - DAY).astimezone(JAKARTA),
                "market_close_wib": settlement(week + 4 * DAY).astimezone(JAKARTA),
                "high": schedule.get("H", 0), "medium": schedule.get("M", 0),
                "low": schedule.get("L", 0), "quiet": schedule.get("H", 0) == 0,
                "basket_move_pct": percentage(movements), **scores[week][currency],
            }


def write_rows(path, rows, columns):
    with path.open("w", encoding="utf-8", newline="") as target:
        writer = csv.DictWriter(target, columns)
        writer.writeheader()
        writer.writerows(rows)


def basket_summary(currency_rows):
    baskets = defaultdict(list)
    for row in currency_rows:
        move, score = row["basket_move_pct"], row["data"]
        if move is not None and score is not None and abs(score) >= .15:
            baskets[row["currency"], row["quiet"]].append(move * (1 if score > 0 else -1))
    result = {}
    for currency in sorted(FX_CURRENCIES):
        result[currency] = {}
        for quiet, label in ((True, "quiet"), (False, "busy")):
            moves = baskets[currency, quiet]
            result[currency][label] = {"n": len(moves),
                                       "direction_agreement": percentage([move > 0 for move in moves]),
                                       "mean_signed_move_pct": percentage(moves)}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Directory containing calendar, HistData and BIS caches")
    parser.add_argument("macro_snapshot", type=Path, help="Normalized TradingView macro history")
    parser.add_argument("output", type=Path)
    parser.add_argument("--pairs", nargs="+", choices=PAIRS, default=PAIRS)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    cache = args.source / "h1"
    cache.mkdir(exist_ok=True)
    calendar = args.source / "ff-hanover.csv"
    weeks = list(make_weeks(LAST_DAY))
    events = read_calendar(calendar)
    rates = read_policy_rates(args.source / "bis-rates.csv")
    scores = score_weeks(args.macro_snapshot, weeks, rates)
    highs, counts = weekly_calendar(events, weeks)
    price_rows = []
    opportunities = defaultdict(list)
    coverage = {}
    pairs = tuple(dict.fromkeys(args.pairs))
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        tasks = {pair: pool.submit(run_pair, pair, args.source / "histdata", cache, LAST_DAY,
                                   scores, counts, highs, rates) for pair in pairs}
        for pair, task in tasks.items():
            result_pair, price_count, weekly, orders = task.result()
            coverage[result_pair] = price_count
            price_rows.extend(weekly)
            for scenario, rows in orders.items():
                opportunities[scenario].extend(rows)
            print(f"{pair}: {price_count:,} H1 candles, {len(weekly)} weekly moves", flush=True)
    currency_rows = list(make_weekly_rows(weeks, counts, scores, price_rows, pairs))
    write_rows(args.output / "weeks_by_currency.csv", currency_rows, list(currency_rows[0]))
    write_rows(args.output / "pair_week_returns.csv", price_rows, list(price_rows[0]))
    signals = [{"scenario": scenario, **row} for scenario, rows in opportunities.items() for row in rows]
    write_rows(args.output / "trade_opportunities.csv", signals, list(signals[0]))
    splits = {"all": weeks, "before_holdout": [week for week in weeks if week < HOLDOUT],
              "holdout": [week for week in weeks if week >= HOLDOUT],
              "holdout_2025": [week for week in weeks if week >= HOLDOUT and week.year == 2025],
              "holdout_2026": [week for week in weeks if week.year == 2026]}
    report = {"start": START, "last_day": LAST_DAY, "pair_coverage": coverage,
              "calendar_weeks": len(weeks), "observed_pair_weeks": len(price_rows),
              "calendar_sha256": hashlib.sha256(calendar.read_bytes()).hexdigest(),
              "macro_sha256": hashlib.sha256(args.macro_snapshot.read_bytes()).hexdigest(),
              "currency_quiet_weeks": Counter(row["currency"] for row in currency_rows if row["quiet"]),
              "currency_macro_coverage": Counter(row["currency"] for row in currency_rows if row["data"] is not None),
              "results": {}}
    for split, days in splits.items():
        day_set = set(days)
        rows = [row for row in price_rows if row["week"] in day_set]
        report["results"][split] = {
            "direction": {model: directional_summary(rows, model) for model in ("data", "growth", "policy")},
            "basket": basket_summary([row for row in currency_rows if row["week_from"] in day_set]),
            "release_diagnostics": release_diagnostics([row for row in opportunities["primary"]
                                                        if row["week"] in day_set]),
            "execution": {name: execute_rules([row for row in opportunities[name] if row["week"] in day_set], days)
                          for name in SCENARIOS},
        }
    holdout_weeks = splits["holdout"]
    report["holdout_pair_subsets"] = {}
    for label, is_usd in (("usd", True), ("cross", False)):
        study_pairs = {pair for pair in pairs if (pair in USD_PAIRS) == is_usd}
        report["holdout_pair_subsets"][label] = {
            "direction": directional_summary([row for row in price_rows
                                               if row["week"] >= HOLDOUT and row["pair"] in study_pairs], "data"),
            "execution": execute_rules([row for row in opportunities["primary"]
                                        if row["week"] >= HOLDOUT and row["pair"] in study_pairs], holdout_weeks),
            "policy_execution": execute_rules([row for row in opportunities["policy"]
                                               if row["week"] >= HOLDOUT and row["pair"] in study_pairs], holdout_weeks),
        }
    (args.output / "report.json").write_text(json.dumps(report, default=str, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
