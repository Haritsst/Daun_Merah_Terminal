"""Cache the monthly Dukascopy H1 bid/ask files used by the Quiet Anchor study."""

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date
import lzma
from pathlib import Path
import time
from urllib.request import Request, urlopen

PAIRS = ("EURUSD", "GBPUSD", "AUDUSD", "NZDUSD", "USDCAD", "USDCHF", "USDJPY")
HOST = "https://www.dukascopy.com/datafeed"


def download(item, root):
    pair, year, month, side = item
    relative = f"{pair}/{year}/{month - 1:02}/{side}_candles_hour_1.bi5"
    target = root / relative
    if target.is_file():
        return
    url = f"{HOST}/{relative}"
    for attempt, delay in enumerate((0, 1, 3, 6)):
        time.sleep(delay)
        try:
            source = url if attempt == 0 else f"{url}?retry={attempt}"
            request = Request(source, headers={"User-Agent": "DaunMerah-Historical-Research/1.0"})
            with urlopen(request, timeout=20) as response:
                data = response.read()
            size = len(lzma.decompress(data))
            if not size or size % 24:
                raise ValueError(f"invalid H1 payload size: {size}")
            target.parent.mkdir(parents=True, exist_ok=True)
            partial = target.with_suffix(".part")
            partial.write_bytes(data)
            partial.replace(target)
            return
        except (OSError, ValueError, lzma.LZMAError) as error:
            failure = error
    raise RuntimeError(f"{relative}: {failure}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--from-month", type=date.fromisoformat, default=date(2019, 12, 1))
    parser.add_argument("--through-month", type=date.fromisoformat, default=date(2026, 11, 1))
    args = parser.parse_args()
    months = [(year, month) for year in range(args.from_month.year, args.through_month.year + 1)
              for month in range(1, 13)
              if (args.from_month.year, args.from_month.month) <= (year, month)
              <= (args.through_month.year, args.through_month.month)]
    items = [(pair, year, month, side) for year, month in months
             for pair in PAIRS for side in ("BID", "ASK")]
    if not items:
        parser.error("the month range is empty")
    failures = []
    with ThreadPoolExecutor(max_workers=8) as pool:
        pending = [pool.submit(download, item, args.root) for item in items]
        for count, future in enumerate(as_completed(pending), 1):
            try:
                future.result()
            except RuntimeError as error:
                failures.append(str(error))
            if count % 140 == 0 or count == len(items):
                print(f"{count - len(failures)}/{len(items)} month/side files available", flush=True)
    if failures:
        raise SystemExit("\n".join(failures))


if __name__ == "__main__":
    main()
