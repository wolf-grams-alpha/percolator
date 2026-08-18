#!/usr/bin/env python3
"""
DIYB market intel bot — polls news feeds for Starbucks / Dunkin / Inspire Brands
and posts new items to a Telegram channel.

Usage:
    python bot.py            # normal run: fetch, dedupe, post
    python bot.py --seed     # mark everything currently in feeds as seen, post nothing
    python bot.py --check    # test every feed URL, report which are live
    python bot.py --dry-run  # print what would post, send nothing
"""

import argparse
import hashlib
import html
import os
import re
import sqlite3
import sys
import time
from datetime import datetime, timezone

import feedparser
import requests

from feeds import FEEDS, KEYWORDS, NEEDS_KEYWORD_FILTER

DB_PATH = os.getenv("INTEL_DB", os.path.join(os.path.dirname(__file__), "seen.db"))
BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
CHAT_ID = os.getenv("TELEGRAM_CHANNEL_ID")  # e.g. "@diyb_intel" or "-1001234567890"

MAX_POSTS_PER_RUN = int(os.getenv("MAX_POSTS_PER_RUN", "25"))
POST_DELAY_SEC = float(os.getenv("POST_DELAY_SEC", "3"))
USER_AGENT = os.getenv(
    "INTEL_USER_AGENT",
    "DIYBarista-Intel/1.0 (contact: ops@diybarista.com)",  # SEC requires a real contact
)


# ---------------------------------------------------------------- storage

def db_connect():
    conn = sqlite3.connect(DB_PATH)
    conn.execute(
        """CREATE TABLE IF NOT EXISTS seen (
               id TEXT PRIMARY KEY,
               source TEXT,
               title TEXT,
               url TEXT,
               first_seen TEXT
           )"""
    )
    conn.commit()
    return conn


def already_seen(conn, item_id):
    cur = conn.execute("SELECT 1 FROM seen WHERE id = ?", (item_id,))
    return cur.fetchone() is not None


def mark_seen(conn, item_id, source, title, url):
    conn.execute(
        "INSERT OR IGNORE INTO seen VALUES (?,?,?,?,?)",
        (item_id, source, title, url, datetime.now(timezone.utc).isoformat()),
    )
    conn.commit()


# ---------------------------------------------------------------- helpers

def normalize_url(url):
    """Strip tracking params and Google News wrappers so the same story from
    two feeds dedupes to one entry."""
    url = re.sub(r"[?&](utm_[^&]+|oc=\d+|hl=[^&]+|gl=[^&]+|ceid=[^&]+)", "", url)
    return url.rstrip("?&/")


def item_key(entry):
    """Dedupe on normalized URL when we have one, else on the title.
    Also hash a squashed title so syndicated reprints collapse together."""
    url = normalize_url(entry.get("link", ""))
    title = re.sub(r"\W+", "", entry.get("title", "")).lower()[:120]
    basis = f"{title}|{url}" if title else url
    return hashlib.sha256(basis.encode("utf-8")).hexdigest()[:32]


def clean(text, limit=None):
    text = re.sub(r"<[^>]+>", "", text or "")
    text = html.unescape(text).strip()
    text = re.sub(r"\s+", " ", text)
    if limit and len(text) > limit:
        text = text[: limit - 1].rsplit(" ", 1)[0] + "…"
    return text


def passes_filter(source_name, entry):
    if source_name not in NEEDS_KEYWORD_FILTER:
        return True
    blob = f"{entry.get('title','')} {entry.get('summary','')}".lower()
    return any(k in blob for k in KEYWORDS)


def published_ts(entry):
    for field in ("published_parsed", "updated_parsed"):
        if entry.get(field):
            try:
                return time.mktime(entry[field])
            except (TypeError, ValueError):
                pass
    return 0.0


# ---------------------------------------------------------------- fetching

def fetch(url):
    resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=25)
    resp.raise_for_status()
    return feedparser.parse(resp.content)


def collect():
    """Return a list of (source_name, emoji, entry) for all enabled feeds."""
    out = []
    for name, url, emoji, enabled in FEEDS:
        if not enabled:
            continue
        try:
            parsed = fetch(url)
        except Exception as exc:  # a dead feed must not kill the run
            print(f"  ! {name}: {exc}", file=sys.stderr)
            continue
        count = 0
        for entry in parsed.entries:
            if not entry.get("link"):
                continue
            if not passes_filter(name, entry):
                continue
            out.append((name, emoji, entry))
            count += 1
        print(f"  · {name}: {count} items")
    return out


# ---------------------------------------------------------------- telegram

def format_message(source, emoji, entry):
    title = clean(entry.get("title", "(untitled)"), 200)
    url = entry.get("link", "")
    summary = clean(entry.get("summary", ""), 280)

    lines = [f"{emoji} <b>{html.escape(title)}</b>"]
    if summary and summary.lower() not in title.lower():
        lines.append(html.escape(summary))
    lines.append(f"<i>{html.escape(source)}</i>")
    lines.append(url)
    return "\n\n".join(lines)


def send(text):
    if not BOT_TOKEN or not CHAT_ID:
        raise RuntimeError("TELEGRAM_BOT_TOKEN and TELEGRAM_CHANNEL_ID must be set")
    resp = requests.post(
        f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
        json={
            "chat_id": CHAT_ID,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": False,
        },
        timeout=25,
    )
    if resp.status_code == 429:
        wait = resp.json().get("parameters", {}).get("retry_after", 30)
        print(f"  rate limited, sleeping {wait}s", file=sys.stderr)
        time.sleep(wait + 1)
        return send(text)
    if not resp.ok:
        print(f"  ! telegram {resp.status_code}: {resp.text[:200]}", file=sys.stderr)
        return False
    return True


# ---------------------------------------------------------------- modes

def check_feeds():
    print("Testing feeds...\n")
    for name, url, _emoji, enabled in FEEDS:
        status = "on " if enabled else "off"
        try:
            parsed = fetch(url)
            n = len(parsed.entries)
            verdict = "OK " if n else "EMPTY"
            print(f"[{status}] {verdict:5} {n:>3} items  {name}")
        except Exception as exc:
            print(f"[{status}] FAIL        {name}  -> {exc}")


def run(seed=False, dry_run=False):
    conn = db_connect()
    print(f"Collecting at {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC")
    items = collect()

    fresh = []
    for source, emoji, entry in items:
        key = item_key(entry)
        if already_seen(conn, key):
            continue
        fresh.append((key, source, emoji, entry))

    # oldest first, so the channel reads chronologically
    fresh.sort(key=lambda t: published_ts(t[3]))

    print(f"\n{len(fresh)} new item(s)")

    if seed:
        for key, source, _emoji, entry in fresh:
            mark_seen(conn, key, source, entry.get("title", ""), entry.get("link", ""))
        print("Seeded — nothing posted. Future runs will only post genuinely new items.")
        return

    posted = 0
    for key, source, emoji, entry in fresh:
        if posted >= MAX_POSTS_PER_RUN:
            print(f"Hit per-run cap ({MAX_POSTS_PER_RUN}); remainder will post next run.")
            break
        msg = format_message(source, emoji, entry)
        if dry_run:
            print("\n--- would post ---\n" + msg)
            posted += 1
            continue
        if send(msg):
            mark_seen(conn, key, source, entry.get("title", ""), entry.get("link", ""))
            posted += 1
            time.sleep(POST_DELAY_SEC)

    print(f"Done. {posted} posted.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", action="store_true", help="mark current items seen, post nothing")
    ap.add_argument("--check", action="store_true", help="test feed URLs and exit")
    ap.add_argument("--dry-run", action="store_true", help="print instead of posting")
    args = ap.parse_args()

    if args.check:
        check_feeds()
    else:
        run(seed=args.seed, dry_run=args.dry_run)
