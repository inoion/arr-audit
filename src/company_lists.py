"""Build the company list by code from public sources. No manual lists.

Each source function returns (companies, note). companies = list of dicts
{name, domain, source, source_url}. If a source fails, it returns [] and the reason.

Source URLs were found by web search, then checked by a direct request:
  YC          https://yc-oss.github.io/api/tags/ai.json   (public JSON; unofficial mirror of the YC directory)
  ProductHunt https://www.producthunt.com/feed?category=artificial-intelligence (Atom feed)
  Forbes      https://www.forbes.com/lists/ai50/          (__NEXT_DATA__ JSON embedded in page)
  a16z        https://a16z.com/100-gen-ai-apps-7/         (Top 100 Gen AI consumer apps, 7th ed.)
  Bessemer    https://ai100.newcomer.co/                  (AI 100 list; linked from bvp.com/collections/the-ai-100)
List pages are fetched with a plain direct request (free). ScrapeOps is used for company sites.
"""
import json
import re
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup

from .text import norm_domain

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/130 Safari/537.36"}

# Domains that are never a company homepage (social, app stores, list owners, CDNs).
NOT_COMPANY = {
    "a16z.com", "a16z.news", "a16z.substack.com", "a16zfrontier.com", "bvp.com", "newcomer.co",
    "substack.com", "x.com", "twitter.com", "linkedin.com", "facebook.com", "instagram.com",
    "youtube.com", "tiktok.com", "apps.apple.com", "apple.com", "play.google.com", "google.com",
    "github.com", "medium.com", "forbes.com", "cerebralvalley.com", "bloomberg.com",
    "pewresearch.org", "cloudfront.net", "producthunt.com", "enable-javascript.com",
    "similarweb.com", "sensortower.com", "ycombinator.com", "microsoft.com", "meta.ai", "nbcnews.com",
    "mayoclinic.org", "sec.gov", "doordash.com", "shopify.com",
}
NOT_COMPANY_TLDS = (".google", ".gov")


def _blocked(domain: str) -> bool:
    return (not domain or "." not in domain or domain.endswith(NOT_COMPANY_TLDS)
            or any(domain == d or domain.endswith("." + d) for d in NOT_COMPANY))


def _get(url):
    r = requests.get(url, headers=UA, timeout=40)
    r.raise_for_status()
    return r


def _outbound_links(url, source, min_text=1):
    """Company = each distinct external link on a list page (excluding NOT_COMPANY)."""
    soup = BeautifulSoup(_get(url).text, "lxml")
    seen, out = set(), []
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if not href.startswith("http"):
            continue
        dom = norm_domain(href)
        if _blocked(dom) or dom in seen:
            continue
        # skip deep article links (e.g. a cited report); a company link is usually a root URL
        if urlparse(href).path.strip("/").count("/") > 1:
            continue
        seen.add(dom)
        name = a.get_text(" ", strip=True)[:80] or dom
        if len(name) < min_text:
            name = dom
        out.append({"name": name, "domain": dom, "source": source, "source_url": url})
    return out


def yc(limit=None):
    url = "https://yc-oss.github.io/api/tags/ai.json"
    data = _get(url).json()
    out = []
    for c in data:
        if c.get("status") != "Active" or not c.get("website"):
            continue
        dom = norm_domain(c["website"])
        if _blocked(dom):
            continue
        out.append({"name": c["name"], "domain": dom, "source": "yc", "source_url": url,
                    "team_size": c.get("team_size") or 0, "top_company": bool(c.get("top_company")),
                    "stage": c.get("stage")})
    return out[:limit] if limit else out, f"{len(data)} AI-tagged companies, {len(out)} active with website"


def product_hunt(limit=None):
    url = "https://www.producthunt.com/feed?category=artificial-intelligence"
    xml = _get(url).text
    entries = xml.count("<entry>")
    # Feed only links to producthunt.com pages and /r/p/<id> redirects. Try resolving one redirect.
    m = re.search(r"https://www\.producthunt\.com/r/p/\d+[^\"&<]*", xml)
    if not m:
        return [], f"feed has {entries} entries but no outbound links"
    r = requests.get(m.group(0), headers=UA, timeout=30, allow_redirects=False)
    loc = r.headers.get("location", "")
    if r.status_code in (301, 302, 303, 307, 308) and loc and not _blocked(norm_domain(loc)):
        # Redirects work: resolve all of them
        out = []
        for rid in sorted(set(re.findall(r"https://www\.producthunt\.com/r/p/\d+", xml))):
            rr = requests.get(rid, headers=UA, timeout=30, allow_redirects=False)
            dom = norm_domain(rr.headers.get("location", ""))
            if not _blocked(dom):
                out.append({"name": dom, "domain": dom, "source": "producthunt", "source_url": url})
        return out[:limit] if limit else out, f"{entries} feed entries"
    return [], (f"feed OK ({entries} entries) but it only gives producthunt.com links; the outbound "
                f"redirect /r/p/<id> returned HTTP {r.status_code} (Cloudflare challenge); the official "
                f"GraphQL API needs a token -> skipped")


def forbes(limit=None):
    url = "https://www.forbes.com/lists/ai50/"
    soup = BeautifulSoup(_get(url).text, "lxml")
    tag = soup.find("script", id="__NEXT_DATA__")
    if not tag:
        return [], "no __NEXT_DATA__ JSON on page"
    data = json.loads(tag.string)

    def walk(o):
        if isinstance(o, dict):
            if "webSite" in o and "name" in o:
                yield o
                return
            for v in o.values():
                yield from walk(v)
        elif isinstance(o, list):
            for v in o:
                yield from walk(v)

    rows = list(walk(data))
    out = []
    for r in rows:
        dom = norm_domain(r.get("webSite") or "") if r.get("webSite") else None
        if dom and _blocked(dom):
            dom = None
        out.append({"name": r["name"], "domain": dom, "source": "forbes_ai50", "source_url": url})
    with_site = sum(1 for c in out if c["domain"])
    return out[:limit] if limit else out, f"{len(rows)} list rows, {with_site} include a website field"


def a16z(limit=None):
    """Cleaned a16z list. Rules: a company link must (1) sit in a <p>/<li> block that holds >= 5
    outbound links (the ranked web/mobile lists; stray links in prose are dropped), (2) point at a
    site root (path '/' or empty), (3) not be a blocked domain. Name = link text if it is 1-4
    words; otherwise the domain stem, capitalised."""
    url = "https://a16z.com/100-gen-ai-apps-7/"
    soup = BeautifulSoup(_get(url).text, "lxml")
    seen, out, dropped = set(), [], 0
    for block in soup.find_all(["p", "li"]):
        links = [a for a in block.find_all("a", href=True) if a["href"].startswith("http")]
        if len(links) < 5:
            dropped += len(links)
            continue
        for a in links:
            href = a["href"]
            dom = norm_domain(href)
            if _blocked(dom) or dom in seen or urlparse(href).path.strip("/"):
                continue
            seen.add(dom)
            text = a.get_text(" ", strip=True)
            name = text if text and len(text.split()) <= 4 else dom.split(".")[0].capitalize()
            out.append({"name": name, "domain": dom, "source": "a16z_top100", "source_url": url})
    return out[:limit] if limit else out, f"{len(out)} companies kept from list blocks; {dropped} stray links dropped"


def bessemer(limit=None):
    """Bessemer AI 100. Each company link carries aria-label="<Name> website"."""
    url = "https://ai100.newcomer.co/"
    soup = BeautifulSoup(_get(url).text, "lxml")
    seen, out = set(), []
    for a in soup.find_all("a", href=True):
        label = a.get("aria-label", "")
        if not label.lower().endswith(" website") or not a["href"].startswith("http"):
            continue
        dom = norm_domain(a["href"])
        if _blocked(dom) or dom in seen:
            continue
        seen.add(dom)
        out.append({"name": label[: -len(" website")].strip(), "domain": dom, "source": "bessemer_ai100",
                    "source_url": url})
    return out[:limit] if limit else out, f"{len(out)} companies (named via aria-label)"


SOURCES = {"forbes_ai50": forbes, "bessemer_ai100": bessemer, "a16z_top100": a16z,
           "yc": yc, "producthunt": product_hunt}


def build_all(con):
    """Run every source, store companies (dedupe on domain). Returns report dict."""
    from .db import add_company
    report = {}
    for name, fn in SOURCES.items():
        try:
            companies, note = fn()
        except Exception as e:  # source broken/blocked: log and move on
            report[name] = {"ok": False, "count": 0, "note": f"{type(e).__name__}: {str(e)[:200]}"}
            continue
        added = sum(add_company(con, c["name"], c["domain"], c["source"], c["source_url"]) for c in companies)
        report[name] = {"ok": len(companies) > 0, "count": len(companies), "added": added, "note": note}
    return report
