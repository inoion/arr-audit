"""Shared HTML helpers."""
import re
from datetime import datetime
from urllib.parse import urlparse

from bs4 import BeautifulSoup

HIDDEN_TAGS = ["script", "style", "noscript", "template", "svg", "iframe", "head"]


def visible_text(html: str) -> str:
    """Visible text only: scripts, styles and other non-rendered tags are removed."""
    soup = BeautifulSoup(html or "", "lxml")
    for t in soup(HIDDEN_TAGS):
        t.decompose()
    return soup.get_text("\n", strip=True)


def norm_domain(url_or_host: str) -> str:
    s = (url_or_host or "").strip()
    if "://" not in s:
        s = "http://" + s
    host = (urlparse(s).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


# ---- published date -----------------------------------------------------------------
# Order of evidence (first hit wins):
#  1. <meta property="article:published_time"> / name="date" / "publish-date" / itemprop="datePublished"
#  2. JSON-LD "datePublished"
#  3. first <time datetime="..."> in the page body
#  4. a visible "Month D, YYYY" / "D Month YYYY" date in the first 1,500 chars of visible text
# Returned as YYYY-MM-DD, or None if nothing found.
META_KEYS = ("article:published_time", "og:published_time", "date", "publish-date", "publish_date",
             "pubdate", "datepublished", "dc.date", "parsely-pub-date", "sailthru.date")
MONTHS = "January|February|March|April|May|June|July|August|September|October|November|December|" \
         "Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec"
TEXT_DATE = re.compile(rf"\b(?:({MONTHS})\.? (\d{{1,2}}),? (20\d\d)|(\d{{1,2}}) ({MONTHS}),? (20\d\d))\b")


def _iso(s: str):
    if not s:
        return None
    m = re.match(r"(20\d\d)-(\d\d)-(\d\d)", s.strip())
    if m:
        return "-".join(m.groups())
    for fmt in ("%B %d %Y", "%b %d %Y", "%d %B %Y", "%d %b %Y"):
        try:
            return datetime.strptime(s.replace(",", "").replace(".", "").replace("Sept", "Sep"), fmt).strftime("%Y-%m-%d")
        except ValueError:
            pass
    return None


def page_date(html: str):
    soup = BeautifulSoup(html or "", "lxml")
    for m in soup.find_all("meta"):
        k = (m.get("property") or m.get("name") or m.get("itemprop") or "").lower()
        if k in META_KEYS and _iso(m.get("content", "")):
            return _iso(m["content"])
    for s in soup.find_all("script", type="application/ld+json"):
        m = re.search(r'"datePublished"\s*:\s*"([^"]+)"', s.string or s.get_text() or "")
        if m and _iso(m.group(1)):
            return _iso(m.group(1))
    t = soup.find("time", datetime=True)
    if t and _iso(t["datetime"]):
        return _iso(t["datetime"])
    m = TEXT_DATE.search(visible_text(html)[:1500])
    if m:
        g = m.groups()
        return _iso(f"{g[0]} {g[1]} {g[2]}" if g[0] else f"{g[3]} {g[4]} {g[5]}")
    return None
