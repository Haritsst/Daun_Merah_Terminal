"""Download HistData's public M1 bid ZIPs for the Quiet Anchor study."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from http.cookiejar import CookieJar
import io
from pathlib import Path
import re
import time
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, Request, build_opener
import zipfile

from download_quiet_anchor_prices import PAIRS

HOST = "https://www.histdata.com"
HEADERS = {"User-Agent": "Mozilla/5.0"}


def fetch(root, pair, year, month=None):
    name = str(year) if month is None else f"{year}{month:02d}"
    target = root / f"{pair}-{name}.zip"
    if target.exists():
        return
    period = str(year) if month is None else f"{year}/{month:02d}"
    url = f"{HOST}/download-free-forex-historical-data/?/ascii/1-minute-bar-quotes/{pair}/{period}"
    for delay in (0, 2, 6):
        time.sleep(delay)
        try:
            client = build_opener(HTTPCookieProcessor(CookieJar()))
            with client.open(Request(url, headers=HEADERS), timeout=25) as response:
                body = response.read().decode("utf-8", "replace")
            form = next((item for item in re.findall(r"(?is)<form.*?</form>", body)
                         if 'action="/get.php"' in item), "")
            fields = dict(re.findall(r'name="(\w+)" id="\w+" value="([^"]+)"', form))
            if fields.get("fxpair") != pair or fields.get("datemonth") != name:
                raise ValueError(f"download form does not match {pair} {name}")
            request = Request(f"{HOST}/get.php", data=urlencode(fields).encode(),
                              headers={**HEADERS, "Referer": url, "Origin": HOST})
            with client.open(request, timeout=60) as response:
                archive = response.read()
            with zipfile.ZipFile(io.BytesIO(archive)) as zipped:
                if not any(entry.endswith(".csv") for entry in zipped.namelist()) or zipped.testzip():
                    raise ValueError("missing CSV or invalid ZIP checksum")
            partial = target.with_suffix(".part")
            partial.write_bytes(archive)
            partial.replace(target)
            return
        except (OSError, ValueError, zipfile.BadZipFile) as error:
            failure = error
    raise RuntimeError(f"{pair} {name}: {failure}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--first-year", type=int, default=2020)
    parser.add_argument("--last-full-year", type=int)
    parser.add_argument("--last-month", default=date(2026, 11, 1), type=date.fromisoformat)
    parser.add_argument("--pairs", nargs="+", default=PAIRS, metavar="PAIR")
    args = parser.parse_args()
    args.root.mkdir(parents=True, exist_ok=True)
    if args.last_full_year is not None:
        periods = [(year, None) for year in range(args.first_year, args.last_full_year + 1)]
    else:
        periods = [(year, None) for year in range(args.first_year, args.last_month.year)]
        if args.first_year <= args.last_month.year:
            periods.extend((args.last_month.year, month) for month in range(1, args.last_month.month + 1))
    if not periods:
        parser.error("the requested period is empty")
    pairs = list(dict.fromkeys(pair.upper() for pair in args.pairs))
    if any(not re.fullmatch(r"[A-Z]{6}", pair) for pair in pairs):
        parser.error("each pair must be a six-letter FX symbol")
    tasks = [(args.root, pair, year, month) for year, month in periods for pair in pairs]
    failures = []
    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = [pool.submit(fetch, *task) for task in tasks]
        for count, future in enumerate(futures, 1):
            try:
                future.result()
            except RuntimeError as error:
                failures.append(str(error))
            if count % 14 == 0 or count == len(futures):
                print(f"{count - len(failures)}/{len(futures)} HistData ZIPs available", flush=True)
    if failures:
        raise SystemExit("\n".join(failures))


if __name__ == "__main__":
    main()
