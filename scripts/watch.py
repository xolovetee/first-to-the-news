#!/usr/bin/env python3
"""See what's new on the news pages you picked. It remembers what it already showed you.

  watch.py FOLDER              list new headlines from every page in FOLDER/pages.txt
  watch.py FOLDER --sent URL "Headline"   remember that you were told about this story

pages.txt has one line per page:   Name | https://address
Feeds (RSS or Atom) work best. Regular web pages work too: it reads the links on them.
Plain Python 3.9+, nothing to install. The first run only learns what's already there.
"""
import datetime
import html
import json
import re
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.found, self.href, self.text = [], None, ""

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.href, self.text = dict(attrs).get("href"), ""

    def handle_data(self, data):
        if self.href:
            self.text += " " + data

    def handle_endtag(self, tag):
        if tag == "a" and self.href:
            self.found.append((self.href, " ".join(self.text.split()), ""))
            self.href = None


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; news-watch)"})
    with urllib.request.urlopen(req, timeout=25) as r:
        return r.read(5_000_000)


def stories(raw, base):
    """[(address, headline, date)] from a feed or a web page"""
    out, start = [], raw.lstrip()[:600].lower()
    if any(x in start for x in (b"<rss", b"<feed", b"<rdf")):
        if b"<!entity" in raw[:4000].lower():
            raise ValueError("this feed isn't safe to read")
        for item in ET.fromstring(raw.lstrip()).iter():
            if item.tag.split("}")[-1] not in ("item", "entry"):
                continue
            got = {}
            for c in item:
                tag = c.tag.split("}")[-1]
                if tag == "link" and c.get("rel", "alternate") == "alternate":
                    got.setdefault("link", (c.get("href") or c.text or "").strip())
                elif tag in ("title", "pubDate", "published", "updated", "date"):
                    got.setdefault("title" if tag == "title" else "when", "".join(c.itertext()).strip())
            if got.get("link") and got.get("title"):
                out.append((got["link"], html.unescape(got["title"]), got.get("when", "")))
    else:
        page = Links()
        page.feed(raw.decode("utf-8", "replace"))
        out = [x for x in page.found if len(x[1].split()) >= 4]       # menus and buttons are shorter than that
    clean = {}
    for link, title, when in out:
        link = urllib.parse.urldefrag(urllib.parse.urljoin(base, link))[0]
        bits = urllib.parse.urlsplit(link)
        keep = "&".join(x for x in bits.query.split("&") if x and not x.startswith("utm_"))      # drop tracking tags
        link = urllib.parse.urlunsplit(bits._replace(query=keep))
        if link.startswith(("http://", "https://")):
            clean.setdefault(link, (title[:200], when))
    return [(k, *v) for k, v in clean.items()]


def main():
    if len(sys.argv) < 2 or sys.argv[1].startswith("-"):
        sys.exit(__doc__)
    root = Path(sys.argv[1]).expanduser()
    pages, memory = root / "pages.txt", root / "seen.json"
    if not pages.exists():
        sys.exit(f"STOPPED: put your pages in {pages}, one per line, like:  Name | https://address")
    seen = {"pages": {}, "sent": [], "failed": {}}
    if memory.exists():
        try:
            seen.update(json.loads(memory.read_text(encoding="utf-8")))
            good = (all(isinstance(v, list) for v in seen["pages"].values()) and all(isinstance(x, dict) for x in seen["sent"])
                    and all(isinstance(v, int) for v in seen["failed"].values()))
        except (ValueError, TypeError, AttributeError):
            good = False
        if not good:
            sys.exit(f"STOPPED: {memory} is damaged. Move it somewhere else, and the next run starts fresh.")
    today = datetime.date.today().isoformat()
    if len(sys.argv) > 2 and (sys.argv[2] != "--sent" or len(sys.argv) != 5):
        sys.exit('STOPPED: to remember a story, use  watch.py FOLDER --sent URL "Headline"')
    if len(sys.argv) == 5:
        seen["sent"] = (seen["sent"] + [{"date": today, "link": sys.argv[3], "headline": sys.argv[4]}])[-200:]
        print("Remembered.")
    else:
        raw = pages.read_bytes()
        text = raw.decode("utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig", "replace")
        listed = [l for l in text.splitlines() if "|" in l and not l.lstrip().startswith("#")]
        if not listed:
            sys.exit(f"STOPPED: there are no pages in {pages} yet. Add one per line, like:  Name | https://address")
        for line in listed:
            name, _, url = (x.strip() for x in line.partition("|"))
            try:
                now = stories(fetch(url), url)
            except Exception as e:
                times = seen["failed"][url] = seen["failed"].get(url, 0) + 1
                print(f"\n{name}: COULD NOT READ ({type(e).__name__}), {times} in a row. Check it by hand: {url}")
                if times == 3:
                    print("  That's three. Tell them once.")
                continue
            seen["failed"].pop(url, None)
            if not now:
                print(f"\n{name}: opened, but I found no headlines. The page may be drawn by code. Look for its RSS feed: {url}")
                continue
            old = seen["pages"].get(url)
            if old is None:
                print(f"\n{name}: first look. Learned {len(now)} headlines.")
            else:
                new = [x for x in now if x[0] not in old]
                print(f"\n{name}: {len(new)} new")
                for link, title, when in new:
                    print(f"  {title}{f'  ({when})' if when else ''}\n  {link}")
            seen["pages"][url] = list(dict.fromkeys([x[0] for x in now] + (old or [])))[:1500]
        if seen["sent"]:
            print("\nALREADY TOLD (don't send these stories again):")
            for x in seen["sent"][-15:]:
                print(f"  {x['date']}  {x['headline']}")
    temp = memory.with_suffix(".tmp")
    try:
        temp.write_text(json.dumps(seen, indent=1, ensure_ascii=False), encoding="utf-8")
        temp.replace(memory)
    except OSError:
        sys.exit(f"STOPPED: I can't save to {memory}, so the next run will repeat these.")


if __name__ == "__main__":
    main()
