"""Compare one quiet and one busy USD pair per CPI/NFP release, using Dukascopy H1."""

import argparse
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
import csv
from dataclasses import asdict, dataclass
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
import hashlib
import json
import lzma
import math
from pathlib import Path
import random
import statistics
import struct
import zipfile
from zoneinfo import ZoneInfo

from download_quiet_anchor_prices import PAIRS

UTC = timezone.utc
NEW_YORK = ZoneInfo("America/New_York")
FIXED_EST = timezone(timedelta(hours=-5))
HOUR = timedelta(hours=1)
DAY = timedelta(days=1)
START = date(2020, 1, 1)
DEVELOPMENT = date(2024, 1, 1)
HOLDOUT = date(2025, 4, 1)
FX_CURRENCIES = {"USD", "EUR", "GBP", "JPY", "CHF", "CAD", "AUD", "NZD"}
BIS_AREAS = {"USD": "US", "EUR": "XM", "GBP": "GB", "JPY": "JP", "CHF": "CH", "CAD": "CA",
             "AUD": "AU", "NZD": "NZ"}
THRESHOLDS = {
    "Core CPI m/m": ("CPI", "%", Decimal("0.05")),
    "CPI m/m": ("CPI", "%", Decimal("0.05")),
    "Non-Farm Employment Change": ("NFP", "K", Decimal("25")),
}


@dataclass(frozen=True)
class Event:
    at: datetime
    currency: str
    impact: str
    title: str
    actual: str
    forecast: str


def read_calendar(path):
    events = []
    seen = set()
    with path.open(encoding="cp1252", newline="") as source:
        for row in csv.reader(source):
            day, clock, currency, impact, title, actual, forecast, _, _, event_id, *_ = row
            if currency not in FX_CURRENCIES or impact not in {"H", "M", "L", "N"}:
                continue
            at = datetime.strptime(f"{day} {clock}", "%Y.%m.%d %H:%M").replace(tzinfo=UTC)
            if event_id in seen:
                raise ValueError(f"Duplicate Forex Factory event ID {event_id}")
            seen.add(event_id)
            events.append(Event(at, currency, impact, title, actual, forecast))
    if not events:
        raise ValueError("No supported calendar events")
    return sorted(events, key=lambda event: event.at)


def surprise(event, unit):
    if not event.actual.endswith(unit) or not event.forecast.endswith(unit):
        return None
    return Decimal(event.actual.removesuffix(unit)) - Decimal(event.forecast.removesuffix(unit))


def drivers(events, last_day):
    releases = defaultdict(list)
    for event in events:
        if event.currency == "USD" and event.impact == "H" and event.title in THRESHOLDS:
            local = event.at.astimezone(NEW_YORK)
            if START <= local.date() <= last_day:
                if local.time() != time(8, 30):
                    raise ValueError(f"Check unexpected driver timestamp against the BLS: {event}")
                releases[local.date()].append(event)
    for local_day, rows in sorted(releases.items()):
        signals = set()
        kinds = set()
        observed = False
        for event in rows:
            kind, unit, threshold = THRESHOLDS[event.title]
            kinds.add(kind)
            difference = surprise(event, unit)
            if difference is not None:
                observed = True
                if abs(difference) >= threshold:
                    signals.add(1 if difference > 0 else -1)
        status = "used"
        if not signals:
            status = "below threshold" if observed else "missing actual/forecast"
        elif len(signals) > 1:
            status = "conflicting surprises"
        yield local_day, rows[0].at, "+".join(sorted(kinds)), status, next(iter(signals)) if len(signals) == 1 else 0


def settlement(day):
    return datetime.combine(day, time(17), NEW_YORK).astimezone(UTC)


def session_day(at):
    local = at.astimezone(NEW_YORK)
    return local.date() + (DAY if local.hour >= 17 else timedelta(0))


def advance_sessions(day, count):
    while count:
        day += DAY
        if day.weekday() < 5:
            count -= 1
    return day


def read_side(path):
    offset_month = int(path.parent.name)
    first = datetime(int(path.parent.parent.name), offset_month + 1, 1, tzinfo=UTC)
    raw = lzma.decompress(path.read_bytes())
    result = {}
    for offset, opened, closed, low, high, volume in struct.iter_unpack(">5if", raw):
        at = first + timedelta(seconds=offset)
        if at.month != first.month or offset % 3600 or at in result:
            raise ValueError(f"Invalid candle timestamp in {path}: {at}")
        if not 0 < low <= min(opened, closed) <= max(opened, closed) <= high or volume < 0:
            raise ValueError(f"Invalid candle in {path}: {at}")
        result[at] = ((opened, high, low, closed), volume)
    if not result:
        raise ValueError(f"No price rows in {path}")
    return result


def read_prices(root, pair, last_day):
    scale = 1000 if pair.endswith("JPY") else 100000
    bars = {}
    month = date(2019, 12, 1)
    while month <= last_day:
        folder = root / pair / str(month.year) / f"{month.month - 1:02}"
        bid = read_side(folder / "BID_candles_hour_1.bi5")
        ask = read_side(folder / "ASK_candles_hour_1.bi5")
        if bid.keys() != ask.keys():
            raise ValueError(f"Unmatched BID / ASK timestamps in {folder}")
        for at, (bid_bar, bid_volume) in bid.items():
            ask_bar, ask_volume = ask[at]
            if bid_volume == 0 or ask_volume == 0:
                continue
            if bid_bar[0] > ask_bar[0] or bid_bar[3] > ask_bar[3]:
                raise ValueError(f"Crossed prices for {pair} at {at}")
            if session_day(at).weekday() < 5:
                bars[at] = tuple(tuple(price / scale for price in side) for side in (bid_bar, ask_bar))
        month = (month.replace(day=28) + timedelta(days=4)).replace(day=1)
    return bars


def spread_profile(bars, pair):
    by_hour = defaultdict(list)
    for at, (bid, ask) in bars.items():
        by_hour[at.astimezone(NEW_YORK).hour].append(ask[0] - bid[0])
    if set(by_hour) != set(range(24)):
        raise ValueError(f"Spread profile does not cover all hours for {pair}")
    return {hour: statistics.median(values) for hour, values in by_hour.items()}


def histdata_archives(root, pair, first_day, last_day):
    archives = []
    for year in range(first_day.year, last_day.year + 1):
        annual = root / f"{pair}-{year}.zip"
        if annual.is_file():
            archives.append(annual)
            continue
        first_month = first_day.month if year == first_day.year else 1
        last_month = last_day.month if year == last_day.year else 12
        archives.extend(root / f"{pair}-{year}{month:02}.zip" for month in range(first_month, last_month + 1))
    return archives


def read_histdata(root, pair, last_day, profile, warmup, first_day=START):
    archives = histdata_archives(root, pair, first_day, last_day)
    first_hour = datetime.combine(first_day, time(), UTC)
    last_hour = settlement(last_day)
    bid = {at: bid_bar for at, (bid_bar, _) in warmup.items() if at < first_hour}
    for archive in archives:
        with zipfile.ZipFile(archive) as data:
            files = [name for name in data.namelist() if name.lower().endswith(".csv")]
            if len(files) != 1:
                raise ValueError(f"Expected one HistData CSV in {archive}")
            with data.open(files[0]) as source:
                bucket = None
                for line in source:
                    stamp, opened, high, low, closed, _ = line.split(b";")
                    key = stamp[:11]
                    if key != bucket:
                        at = datetime.strptime(key.decode("ascii"), "%Y%m%d %H").replace(tzinfo=FIXED_EST)
                        at = at.astimezone(UTC)
                        bucket = key
                        accept = first_hour <= at < last_hour and session_day(at).weekday() < 5
                    if not accept:
                        continue
                    values = float(opened), float(high), float(low), float(closed)
                    if not 0 < values[2] <= min(values[0], values[3]) <= max(values[0], values[3]) <= values[1]:
                        raise ValueError(f"Invalid M1 bar in {archive}: {stamp}")
                    if at in bid:
                        prior = bid[at]
                        values = prior[0], max(prior[1], values[1]), min(prior[2], values[2]), values[3]
                    bid[at] = values
    return {at: (bar, tuple(price + profile[at.astimezone(NEW_YORK).hour] for price in bar))
            for at, bar in bid.items()}


def read_policy_rates(path):
    rates = defaultdict(dict)
    with path.open(encoding="utf-8-sig", newline="") as source:
        for row in csv.DictReader(source):
            if row["FREQ"] == "D" and row["REF_AREA"] in BIS_AREAS.values() and row["OBS_VALUE"]:
                value = float(row["OBS_VALUE"])
                if math.isfinite(value):
                    rates[row["REF_AREA"]][date.fromisoformat(row["TIME_PERIOD"])] = value
    output = {}
    for currency, area in BIS_AREAS.items():
        series = rates[area]
        dates = sorted(series)
        if not dates or dates[0] > START or (dates[-1] - dates[0]).days < 365:
            raise ValueError(f"Insufficient daily BIS coverage for {currency}")
        output[currency] = dates, series
    return output


def daily_atr(bars):
    sessions = defaultdict(list)
    for at, (bid, ask) in sorted(bars.items()):
        sessions[session_day(at)].append(tuple((b + a) / 2 for b, a in zip(bid, ask)))
    ranges = []
    result = {}
    previous = None
    atr = None
    for day, mid in sorted(sessions.items()):
        if len(mid) < 12:
            continue
        high = max(bar[1] for bar in mid)
        low = min(bar[2] for bar in mid)
        true_range = high - low if previous is None else max(high - low, high - previous, previous - low)
        previous = mid[-1][3]
        ranges.append(true_range)
        if len(ranges) == 14:
            atr = statistics.mean(ranges)
        elif atr is not None:
            atr = (13 * atr + true_range) / 14
        if atr is not None:
            result[day] = atr
    return result


def fill_exit(executable, direction, stop, target):
    opened, high, low, _ = (direction * value for value in executable)
    favorable, adverse = max(high, low), min(high, low)
    if opened <= stop:
        return opened, "stop gap"
    if opened >= target:
        return target, "target"
    if adverse <= stop:
        return stop, "stop (both hit)" if favorable >= target else "stop"
    if favorable >= target:
        return target, "target"
    return None


def rollovers(pair, entry, bar_start):
    day = entry.astimezone(NEW_YORK).date()
    triple_day = 3 if pair == "USDCAD" else 2
    while settlement(day) <= bar_start:
        if day.weekday() < 5 and entry < settlement(day):
            yield day, 3 if day.weekday() == triple_day else 1
        day += DAY


def funding_cost(pair, side, rolls, history, timestamps, rates, markup):
    legs = [rates[pair[:3]], rates[pair[3:]]]
    cost = 0
    for day, units in rolls:
        last_quote = timestamps[bisect_left(timestamps, settlement(day)) - 1]
        midpoint = statistics.mean(bar[3] for bar in history[last_quote])
        base, quote = (values[dates[bisect_right(dates, day) - 1]] for dates, values in legs)
        cost += midpoint * (markup - side * (base - quote)) * units / 36500
    return cost


@dataclass(frozen=True)
class Trade:
    pair: str
    side: str
    exit_at: datetime
    reason: str
    entry: float
    exit: float
    risk_pips: float
    entry_spread_pips: float
    commission_pips: float
    funding_pips: float
    rollover_days: int
    net_r: float


def simulate(pair, history, timestamps, entry_at, deadline, bias, atr, rates, markup, slip_pips):
    if entry_at not in history:
        raise ValueError(f"Missing H1 entry for {pair} at {entry_at}")
    side = bias if pair.startswith("USD") else -bias
    pip = .01 if pair.endswith("JPY") else .0001
    bid, ask = history[entry_at]
    entry = side * (ask[0] if side > 0 else bid[0]) + slip_pips * pip
    stop = entry - atr
    target = entry + 1.5 * atr

    left = bisect_left(timestamps, entry_at)
    right = bisect_left(timestamps, deadline)
    for at in timestamps[left:right]:
        executable = history[at][0 if side > 0 else 1]
        fill = fill_exit(executable, side, stop, target)
        if fill:
            price, reason = fill
            if reason.startswith("stop"):
                price -= slip_pips * pip
            exit_at = at + HOUR
            break
    else:
        at = timestamps[right - 1]
        quote_side = 0 if side > 0 else 1
        if at == deadline - HOUR:
            price = side * history[at][quote_side][3] - slip_pips * pip
            exit_at = deadline
            reason = "time"
        else:
            if right == len(timestamps):
                raise ValueError(f"No H1 quotes from the planned exit for {pair} at {deadline}")
            at = timestamps[right]
            price = min(side * history[at][quote_side][0] - slip_pips * pip, target)
            exit_at = at
            reason = "time at next quote"

    commission_pips = .70
    rolls = list(rollovers(pair, entry_at, at))
    carry = funding_cost(pair, side, rolls, history, timestamps, rates, markup)
    return Trade(pair, "long" if side > 0 else "short", exit_at, reason, side * entry,
                 side * price, atr / pip, (ask[0] - bid[0]) / pip, commission_pips, carry / pip,
                 sum(units for _, units in rolls), (price - entry - commission_pips * pip - carry) / atr)


def summary(values):
    equity = peak = drawdown = 0
    for value in values:
        equity += value
        peak = max(peak, equity)
        drawdown = max(drawdown, peak - equity)
    count = len(values)
    return {"n": count, "total_r": equity, "mean_r": equity / count if count else None,
            "win_rate": sum(v > 0 for v in values) / count if count else None, "max_drawdown_r": drawdown}


def infer(dated_returns):
    if not dated_returns:
        return None
    blocks = defaultdict(list)
    origin = dated_returns[0][0]
    for day, value in dated_returns:
        blocks[(day - origin).days // 28].append(value)
    sums = [sum(group) for group in blocks.values()]
    counts = [len(group) for group in blocks.values()]
    if len(counts) < 4:
        return None
    mean = sum(sums) / sum(counts)
    rng = random.Random(20261201)
    estimates = []
    for _ in range(10000):
        sample = rng.choices(range(len(counts)), k=len(counts))
        estimates.append(sum(sums[index] for index in sample) / sum(counts[index] for index in sample))
    estimates.sort()
    p_value = (1 + sum(estimate - mean >= mean for estimate in estimates)) / (1 + len(estimates))
    return {"blocks": len(counts), "ci95": [estimates[249], estimates[9749]], "p_greater": p_value}


def compare(rows):
    paired = [row for row in rows if row["paired"]]
    standalone = [row for row in rows if row["standalone"]]
    return {
        "quiet": summary([row["quiet"].net_r for row in paired]),
        "busy": summary([row["busy"].net_r for row in paired]),
        "delta": infer([(row["day"], row["quiet"].net_r - row["busy"].net_r) for row in paired]),
        "standalone_quiet": summary([row["quiet"].net_r for row in standalone]),
        "standalone_inference": infer([(row["day"], row["quiet"].net_r) for row in standalone]),
    }


def run(events, prices, last_day, rates, *, delay=60, markup=1, slip_pips=.25, weekly_only=False):
    highs = {currency: [event.at for event in events if event.currency == currency and event.impact == "H"]
             for currency in FX_CURRENCIES - {"USD"}}
    price_data = {pair: (history, sorted(history), daily_atr(history)) for pair, history in prices.items()}
    results = []
    audit = []
    paired_available = standalone_available = datetime.min.replace(tzinfo=UTC)
    for day, released, kind, status, direction in drivers(events, last_day):
        audit_row = {"day": day, "released_utc": released, "driver": kind,
                     "status": status, "usd_direction": direction}
        audit.append(audit_row)
        if status != "used":
            continue
        entry = released + timedelta(minutes=delay)
        if entry.minute or entry.second:
            entry = entry.replace(minute=0, second=0) + HOUR
        end_day = advance_sessions(day, 5)
        if end_day > last_day:
            audit_row["status"] = "incomplete price horizon"
            continue
        deadline = settlement(end_day)
        sunday = day - timedelta(days=day.weekday() + 1)
        friday = day + timedelta(days=4 - day.weekday())
        week_start = settlement(sunday)
        calendar_end = settlement(friday) if weekly_only else max(settlement(friday), deadline)
        groups = {True: [], False: []}
        for pair, (history, timestamps, atrs) in price_data.items():
            anchor = pair.replace("USD", "")
            num_highs = bisect_left(highs[anchor], calendar_end) - bisect_left(highs[anchor], week_start)
            idx = bisect_left(timestamps, entry)
            if idx < 24 or entry not in history:
                continue
            atr_days = sorted(atrs)
            atr_index = bisect_left(atr_days, day)
            if atr_index == 0:
                continue
            atr = atrs[atr_days[atr_index - 1]]
            typical_spread = statistics.median((history[at][1][0] - history[at][0][0]) / atr
                                               for at in timestamps[idx - 24:idx])
            groups[num_highs == 0].append((typical_spread, pair, atr, num_highs))
        trades = {}
        for is_quiet, name in ((True, "quiet"), (False, "busy")):
            if groups[is_quiet]:
                _, pair, atr, num_highs = min(groups[is_quiet])
                history, timestamps, _ = price_data[pair]
                trades[name] = simulate(pair, history, timestamps, entry, deadline, direction, atr,
                                        rates, markup, slip_pips)
                audit_row[f"{name}_pair"] = pair
                audit_row[f"{name}_high_count"] = num_highs
        quiet = trades.get("quiet")
        busy = trades.get("busy")
        paired = bool(quiet and busy and entry >= paired_available)
        standalone = bool(quiet and entry >= standalone_available)
        audit_row["paired"] = paired
        audit_row["standalone"] = standalone
        if paired:
            paired_available = max(quiet.exit_at, busy.exit_at)
        if standalone:
            standalone_available = quiet.exit_at
        result = {"day": day, "kind": kind, "paired": paired, "standalone": standalone, **trades}
        results.append(result)
        for name, trade in trades.items():
            for field, value in asdict(trade).items():
                audit_row[f"{name}_{field}"] = value

    windows = {"all": results, "2020–2023": [row for row in results if row["day"] < DEVELOPMENT],
               "2024–Mar 2025": [row for row in results if DEVELOPMENT <= row["day"] < HOLDOUT],
               "Apr 2025 onward": [row for row in results if row["day"] >= HOLDOUT]}
    for year in range(START.year, last_day.year + 1):
        windows[str(year)] = [row for row in results if row["day"].year == year]
    for kind in ("CPI", "NFP"):
        windows[f"holdout {kind}"] = [row for row in windows["Apr 2025 onward"] if row["kind"] == kind]
    statuses = Counter(row["status"] for row in audit)
    return {label: compare(rows) for label, rows in windows.items()}, statuses, audit


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("calendar", type=Path, help="Hanover's UTC CSV export (13 columns, no header)")
    parser.add_argument("prices", type=Path, help="HistData ZIP cache")
    parser.add_argument("dukascopy", type=Path, help="Dukascopy bid/ask cache, at least December 2019")
    parser.add_argument("bis_rates", type=Path, help="Daily BIS WS_CBPOL SDMX CSV")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--last-day", default=date(2026, 11, 13), type=date.fromisoformat)
    parser.add_argument("--verify-dukascopy-through", type=date.fromisoformat)
    args = parser.parse_args()
    events = read_calendar(args.calendar)
    if events[0].at.date() > START or events[-1].at.date() < args.last_day:
        raise ValueError("Calendar does not span the requested window")
    warmup = {pair: read_prices(args.dukascopy, pair, date(2019, 12, 31)) for pair in PAIRS}
    profiles = {pair: spread_profile(bars, pair) for pair, bars in warmup.items()}
    prices = {pair: read_histdata(args.prices, pair, args.last_day, profiles[pair], warmup[pair]) for pair in PAIRS}
    rates = read_policy_rates(args.bis_rates)
    main_results, statuses, audit = run(events, prices, args.last_day, rates)
    wide_spread = {pair: {at: (bid, tuple(a + (a - b) for a, b in zip(ask, bid)))
                          for at, (bid, ask) in history.items()} for pair, history in prices.items()}
    stress, _, _ = run(events, wide_spread, args.last_day, rates, markup=2, slip_pips=.5)
    earlier, _, _ = run(events, prices, args.last_day, rates, delay=0)
    weekly, _, _ = run(events, prices, args.last_day, rates, weekly_only=True)
    args.out.mkdir(parents=True, exist_ok=True)
    report = {"last_day": args.last_day.isoformat(),
              "calendar_sha256": hashlib.sha256(args.calendar.read_bytes()).hexdigest(),
              "calendar_rows": sum(START <= event.at.date() <= args.last_day for event in events),
              "active_bars": {pair: len(bars) for pair, bars in prices.items()},
              "last_bar_utc": {pair: max(bars).isoformat() for pair, bars in prices.items()},
              "release_status": statuses, "primary": main_results, "higher_cost": stress,
              "earlier_entry": earlier, "release_week_only": weekly}
    if args.verify_dukascopy_through:
        through = args.verify_dukascopy_through
        actual = {pair: read_prices(args.dukascopy, pair, through) for pair in PAIRS}
        actual_results, _, _ = run(events, actual, through, rates)
        modeled_results, _, _ = run(events, prices, through, rates)
        report["price_source_check"] = {"through": through.isoformat(), "per_pair_observed_bars": {
            pair: len(bars) for pair, bars in actual.items()},
            "dukascopy_actual_bid_ask": actual_results["all"], "histdata_modeled_ask": modeled_results["all"]}
    (args.out / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    with (args.out / "release-audit.csv").open("w", encoding="utf-8", newline="") as output:
        columns = list(dict.fromkeys(key for row in audit for key in row))
        writer = csv.DictWriter(output, columns)
        writer.writeheader()
        writer.writerows(audit)
    print(json.dumps({label: main_results[label] for label in ("all", "Apr 2025 onward")}, indent=2))


if __name__ == "__main__":
    main()
