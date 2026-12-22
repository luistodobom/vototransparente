"""Download the Parliament's official open-data 'Iniciativas' JSON dumps.

Source: https://www.parlamento.pt/Cidadania/Paginas/DAIniciativas.aspx
Each legislature has an `Iniciativas<LEG>_json.txt` file with every initiative,
its authors, all procedural events and every plenary vote (per-party detail).

The index pages are on www.parlamento.pt, which refuses GitHub-hosted runners (403); the files themselves are on
app.parlamento.pt, which does not. So every direct link found on the index pages is remembered in
data/scraped/opendata_links.json (committed) and used when the index pages are refused.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

from .config import LEGISLATURES, OPENDATA_DIR, OPENDATA_INDEX, SCRAPED, USER_AGENT

LINKS = SCRAPED / "opendata_links.json"

S = requests.Session()
S.headers["User-Agent"] = USER_AGENT


class Blocked(SystemExit):
    """The site answered 403 to this machine's network. Uncaught, it ends the program with its message."""

    def __init__(self, url: str):
        super().__init__(f"BLOCKED: {url} answered 403 Forbidden to this machine's network. "
                         "Nothing was changed. Run `make update` from a computer that can open the site.")


def warn(msg: str) -> None:
    """Print a warning; the `::warning::` prefix also shows it on the GitHub Actions run page."""
    print(f"::warning::{msg}", flush=True)


def _get(url: str, **kw) -> requests.Response:
    for attempt in range(6):
        try:
            r = S.get(url, timeout=120, **kw)
            if r.status_code == 403:
                raise Blocked(url)  # the network is refused: repeating the request does not help
            r.raise_for_status()
            return r
        except requests.RequestException as e:  # pragma: no cover - network
            wait = 2 ** attempt
            print(f"  retry {attempt + 1} for {url[:80]}… ({e}); sleeping {wait}s", file=sys.stderr)
            time.sleep(wait)
    raise RuntimeError(f"failed to GET {url}")


def legislature_pages() -> dict[str, str]:
    soup = BeautifulSoup(_get(OPENDATA_INDEX).text, "lxml")
    out = {}
    for a in soup.find_all("a", href=True):
        txt = a.get_text(strip=True)
        if txt.endswith(" Legislatura") and "DAIniciativas.aspx" in a["href"]:
            out[txt.split()[0]] = urljoin(OPENDATA_INDEX, a["href"])
    return out


def json_link(leg_page: str, leg: str) -> str:
    soup = BeautifulSoup(_get(leg_page).text, "lxml")
    for a in soup.find_all("a", href=True):
        if a.get_text(strip=True) == f"Iniciativas{leg}_json.txt":
            return a["href"]
    raise RuntimeError(f"JSON link for {leg} not found on {leg_page}")


def direct_link(name: str, find) -> str:
    """Direct link to open-data file `name`: looked up with `find()`, or the last known one if that is blocked."""
    known = json.loads(LINKS.read_text()) if LINKS.exists() else {}
    try:
        url = find()
    except Blocked:
        if name not in known:
            raise
        warn(f"www.parlamento.pt refused this machine (403); using the last known direct link for {name}")
        return known[name]
    if known.get(name) != url:
        known[name] = url
        LINKS.write_text(json.dumps(known, indent=1, sort_keys=True) + "\n")
    return url


def save_json(url: str, dest) -> None:
    """Download `url` to `dest`, keeping the existing file unless the answer is complete, valid JSON."""
    content = _get(url).content
    try:
        json.loads(content.decode("utf-8-sig"))
    except ValueError as e:
        raise RuntimeError(f"{url} did not return valid JSON ({e}); keeping the previous {dest.name}") from e
    dest.write_bytes(content)


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--legs", nargs="*", default=LEGISLATURES)
    p.add_argument("--force", action="store_true", help="re-download every requested legislature")
    p.add_argument("--refresh", nargs="*", default=[], metavar="LEG",
                   help="re-download only these legislatures (e.g. the current one); others are used from cache")
    a = p.parse_args(argv)
    pages: dict[str, str] = {}

    def find(leg: str) -> str:
        pages.update(pages or legislature_pages())
        return json_link(pages[leg], leg)

    for leg in a.legs:
        dest = OPENDATA_DIR / f"Iniciativas{leg}.json"
        if dest.exists() and not (a.force or leg in a.refresh):
            print(f"{leg}: cached ({dest.stat().st_size / 1e6:.1f} MB)")
            continue
        url = direct_link(f"Iniciativas{leg}", lambda: find(leg))
        print(f"{leg}: downloading…")
        save_json(url, dest)
        print(f"{leg}: {dest.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
