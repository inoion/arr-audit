"""Crawl, in three resumable steps. Only links found on fetched pages are followed; URLs are never guessed.

1. Homepage:  https://<domain>/
2. Section pages (pricing, about, blog, press) linked from the homepage. MATCH RULES (exact, no substrings):
   - path rule: some path segment EQUALS one of the type's words (path depth <= 2),
       e.g. /pricing, /about, /company/about-us, /blog, /news, /en/press
   - text rule: the whole link text EQUALS one of the type's phrases (case-insensitive)
   - subdomain rule: blog.<domain> -> blog; news./press./newsroom.<domain> -> press
   Path beats subdomain beats text; among equals the shorter URL wins. No match = "not found"
   (valid, logged). If blog and press resolve to the same URL it is stored once, as blog.
3. Posts (page_type='post'), up to MAX_EXTRA_PER_COMPANY (15) per company, filled in this order:
   a) strong revenue-news links: same-site link on the homepage or a blog/press listing page whose
      link text or URL words include STRONG_WORDS (revenue, ARR, run rate, funding, raise(s/d),
      milestone, series A-H) AND that is a news-type URL (Phase 3): the path has a NEWS_SECTIONS
      segment (blog, press, news, newsroom, investors, announcements, ...) with something after it,
      or the host is a blog./news./press. subdomain, or the URL is dated (/2025/ or /2025/03/ or
      a 2025-03-12 slug). Product/feature pages such as /billing or /revenue-recognition never count;
   b) latest posts: up to LATEST_POSTS (10) post-like links from each blog/press listing page, in page
      order (assumption: listing pages show newest first). Post-like = same site, under the listing
      path (or a root-level slug with 3+ hyphens), last segment has a hyphen or digit, and no
      tag/category/author/page/legal/sub-listing segment;
   c) weak revenue-news links (customers, growth) fill any slots left; same news-type URL rule, or a
      customer-story URL.
   Customer-story / case-study pages (URL has /customers/, /customer/, /case-stud..., /customer-stories/,
   /stories/) are capped at MAX_CUSTOMER_STORIES (3) per company, whichever step picked them.
   The page date is stored when the page shows one (see text.page_date).
   Stored post rows that are no longer selected are removed, so the cap holds across re-runs.
   Same-site URLs are stored without "www." so the same page is not fetched twice.

Resumable: a URL already stored with a result is skipped. Rows with error 'skipped_cap' are retried
only while paid budget is left (no credits were spent on them). --retry-failed also retries other failures.

Dead domains (Phase 3): after the homepage step a company is marked list_status='dead' if the
homepage text looks parked/for sale (PARKED), or the homepage returned 404, or it failed on every
ladder option (not because of the paid cap). dead_reason says which. Dead companies are excluded from percentages.
"""
import re
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from .db import delete_page, page_by_type, page_by_url, read_html, save_page
from .scrapeops_client import LADDER, fetch_iter, paid_budget_left
from .text import norm_domain, page_date, visible_text

SECTION_TYPES = ("pricing", "about", "blog", "press")
PATH_WORDS = {
    "pricing": {"pricing", "plans", "plans-and-pricing", "plans-pricing"},
    "about": {"about", "about-us", "aboutus", "who-we-are", "our-story"},
    "blog": {"blog", "blogs"},
    "press": {"press", "news", "newsroom", "press-releases", "media", "in-the-news"},
}
TEXT_WORDS = {
    "pricing": {"pricing", "plans", "plans & pricing", "plans and pricing", "see pricing", "view pricing"},
    "about": {"about", "about us", "our story", "who we are"},
    "blog": {"blog", "our blog"},
    "press": {"press", "news", "newsroom", "press releases", "media", "in the news"},
}
SUBDOMAIN_TYPES = {"blog": "blog", "news": "press", "press": "press", "newsroom": "press"}

LATEST_POSTS = 10
MAX_EXTRA_PER_COMPANY = 15
STRONG_WORDS = re.compile(r"\b(revenue|revenues|arr|run[- ]rate|funding|raises?|raised|milestones?"
                          r"|series[- ][a-h])\b", re.I)
WEAK_WORDS = re.compile(r"\b(customers?|growth)\b", re.I)
MAX_CUSTOMER_STORIES = 3
NEWS_SECTIONS = {"blog", "blogs", "press", "news", "newsroom", "press-releases", "investors", "investor",
                 "investor-relations", "ir", "announcements", "announcement", "updates", "company-news"}
NEWS_SUBDOMAINS = {"blog", "news", "press", "newsroom", "investors", "ir"}
DATED_URL = re.compile(r"/20[0-3]\d/(?:[01]?\d/)?|\b20[0-3]\d-[01]\d-[0-3]\d\b")
CUSTOMER_STORY_URL = re.compile(r"/customers?/|/case-stud|/customer-stories/|/stories/", re.I)
NOT_POST_SEGMENTS = {"tag", "tags", "category", "categories", "author", "authors", "page", "search", "feed",
                     "rss", "topics", "topic", "archive", "archives", "subscribe", "login", "signup",
                     "press-releases", "media-coverage", "in-the-news", "terms-of-use", "terms-of-service",
                     "privacy-policy", "cookie-policy", "acceptable-use-policy"}
PARKED = re.compile(r"this domain (?:name )?(?:is|may be) for sale|buy this domain|domain is parked|parked free"
                    r"|hugedomains|sedo domain parking|godaddy.{0,40}parked|domain (?:name )?is available for"
                    r"|the domain .{1,60} (?:is|may be) for sale|afternic|parkingcrew|bodis\.com"
                    r"|this domain has expired|domain has been registered.{0,40}(?:godaddy|namecheap)", re.I)


def _same_site(href_domain: str, home_domain: str) -> bool:
    return href_domain == home_domain or href_domain.endswith("." + home_domain)


def _base(soup, base_url, home_domain):
    """ScrapeOps does not return the final URL after redirects, so relative links are resolved against
    <base href>, else <link rel=canonical>, else og:url (if same site), else the requested URL."""
    cands = [(soup.find("base", href=True) or {}).get("href")]
    for l in soup.find_all("link", href=True):
        if "canonical" in (l.get("rel") or []):
            cands.append(l["href"])
    og = soup.find("meta", property="og:url")
    cands.append(og.get("content") if og else None)
    for c in cands:
        if c and c.startswith("http") and _same_site(norm_domain(c), home_domain):
            return c
    return base_url


def _links(html, base_url, home_domain):
    """Yield (absolute_url, link_text, path_segments) for same-site http links."""
    soup = BeautifulSoup(html, "lxml")
    base_url = _base(soup, base_url, home_domain)
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if href.startswith(("mailto:", "tel:", "javascript:", "#")):
            continue
        url = urljoin(base_url, href).split("#")[0]
        p = urlparse(url)
        if p.scheme not in ("http", "https") or not _same_site(norm_domain(url), home_domain):
            continue
        if p.netloc.lower() == "www." + home_domain:  # one spelling per URL, so stored pages are reused
            url = p._replace(netloc=home_domain).geturl()
        segs = [s for s in p.path.lower().split("/") if s]
        yield url, " ".join(a.get_text(" ", strip=True).lower().split()), segs


def find_page_links(html: str, base_url: str, home_domain: str) -> dict:
    """Return {page_type: url} for section pages linked from the homepage (exact matches only)."""
    best = {}  # type -> (score, len(url), url); lower is better
    for url, text, segs in _links(html, base_url, home_domain):
        sub = norm_domain(url).split(".")[0] if norm_domain(url) != home_domain else ""
        for ptype in SECTION_TYPES:
            score = None
            if segs and len(segs) <= 2 and any(s in PATH_WORDS[ptype] for s in segs):
                score = 0
            elif sub and not segs and SUBDOMAIN_TYPES.get(sub) == ptype:
                score = 1
            elif text in TEXT_WORDS[ptype]:
                score = 2
            if score is not None:
                cand = (score, len(url), url)
                if ptype not in best or cand < best[ptype]:
                    best[ptype] = cand
    return {k: v[2] for k, v in best.items()}


def _is_post_link(url, segs, listing_url, home_domain):
    if not segs or any(s in NOT_POST_SEGMENTS for s in segs) or "page=" in urlparse(url).query:
        return False
    last = segs[-1]
    if not ("-" in last or any(ch.isdigit() for ch in last)):
        return False
    lp = urlparse(listing_url)
    lsegs = [s for s in lp.path.lower().split("/") if s]
    same_host = norm_domain(url) == norm_domain(listing_url)
    if same_host and lsegs and segs[:len(lsegs)] == lsegs and len(segs) > len(lsegs):
        return True  # /blog/<slug>
    if same_host and not lsegs and norm_domain(url) != home_domain:
        return True  # blog.example.com/<slug>
    return len(segs) == 1 and last.count("-") >= 3  # root-level slug, e.g. /introducing-the-x-model


def find_post_links(listing_html, listing_url, home_domain):
    listing_url = _base(BeautifulSoup(listing_html, "lxml"), listing_url, home_domain)
    out = []
    for url, _text, segs in _links(listing_html, listing_url, home_domain):
        if url.rstrip("/") != listing_url.rstrip("/") and _is_post_link(url, segs, listing_url, home_domain):
            if url not in out:
                out.append(url)
    return out


def is_news_url(url, segs, home_domain):
    """Phase 3 rule: a news-type URL is under a news section, on a news subdomain, or dated."""
    if not segs or any(s in NOT_POST_SEGMENTS for s in segs):
        return False
    if any(s in NEWS_SECTIONS for s in segs[:-1]):
        return True
    host = norm_domain(url)
    if host != home_domain and host.split(".")[0] in NEWS_SUBDOMAINS:
        return True
    return bool(DATED_URL.search(urlparse(url).path))


def is_customer_story(url):
    return bool(CUSTOMER_STORY_URL.search(urlparse(url).path))


def find_revenue_links(html, base_url, home_domain, rx, allow_customer=False):
    out = []
    for url, text, segs in _links(html, base_url, home_domain):
        words = " ".join(segs).replace("-", " ").replace("_", " ")
        if not segs or url in out or not (rx.search(text) or rx.search(words)):
            continue
        if is_news_url(url, segs, home_domain) or (allow_customer and is_customer_story(url)):
            out.append(url)
    return out


def _read(row):
    return read_html(row["html_path"])


def crawl(con, companies, retry_failed=False, log=print):
    """companies: sqlite rows (id, domain). Returns stats dict for this run."""
    stats = {"attempted": 0, "ok": 0, "failed": 0, "skipped_cap": 0, "already_stored": 0,
             "posts_attempted": 0, "posts_ok": 0, "paid_attempts": 0, "dead": 0, "not_linked": []}

    def need(cid, url):
        row = page_by_url(con, cid, url)
        if row is None or (row["error"] == "skipped_cap" and paid_budget_left() > 0) \
                or (retry_failed and not row["html_path"] and row["error"] != "skipped_cap"):
            return True
        stats["already_stored"] += 1
        return False

    def run_batch(tasks):
        """tasks: list of (company_id, page_type, url, parent_page_id). Saved as each fetch finishes."""
        if not tasks:
            return
        for i, r in fetch_iter([(i, t[2]) for i, t in enumerate(tasks)]):
            cid, ptype, url, parent = tasks[i]
            pdate = page_date(r["html"]) if r["ok"] and ptype == "post" else None
            save_page(con, cid, ptype, url, r, parent_page_id=parent, published_date=pdate)
            stats["attempted"] += 1
            stats["ok" if r["ok"] else "failed"] += 1
            stats["skipped_cap"] += int(bool(r.get("skipped_cap")))
            stats["paid_attempts"] += r.get("paid_attempts", 0)
            if ptype == "post":
                stats["posts_attempted"] += 1
                stats["posts_ok"] += int(r["ok"])
            log(f"  [{'OK ' if r['ok'] else 'ERR'}] {ptype:8} {url[:90]}  ({', '.join(r.get('attempts', []))})")

    # 1) homepages
    tasks = []
    for c in companies:
        url = f"https://{c['domain']}/"
        if need(c["id"], url):
            tasks.append((c["id"], "homepage", url, None))
    log(f"Step 1: {len(tasks)} homepages to fetch")
    run_batch(tasks)
    live = []
    for c in companies:  # dead / parked check (no extra fetch)
        h = page_by_type(con, c["id"], "homepage")
        reason = None
        if h and h["html_path"]:
            m = PARKED.search(visible_text(_read(h))[:3000])
            if m:
                reason = f"parked: '{m.group(0)[:60]}'"
        elif h and h["error"] != "skipped_cap" and (h["status_code"] == 404 or
                len((h["error"] or "").split("tried:")[-1].split(",")) >= len(LADDER)):
            reason = f"unreachable: {(h['error'] or '')[:150]}"
        if reason:
            con.execute("UPDATE companies SET list_status='dead', dead_reason=? WHERE id=?", (reason, c["id"]))
            stats["dead"] += 1
            log(f"  dead: {c['domain']} ({reason})")
        else:
            if c["list_status"] in ("dead", "parked"):
                con.execute("UPDATE companies SET list_status='ok', dead_reason=NULL WHERE id=?", (c["id"],))
            if h and h["html_path"]:
                live.append(c)
    con.commit()
    companies = live

    # 2) section pages linked from homepage
    tasks = []
    for c in companies:
        home = page_by_type(con, c["id"], "homepage")
        links = find_page_links(_read(home), home["url"], c["domain"])
        if links.get("press") and links.get("press") == links.get("blog"):
            del links["press"]
        for ptype in SECTION_TYPES:
            old = page_by_type(con, c["id"], ptype)
            if old and old["url"] != links.get(ptype):
                delete_page(con, old["id"])  # older match no longer valid under the current rules
                log(f"  removed old {ptype} match for {c['domain']}: {old['url']}")
            if ptype not in links:
                stats["not_linked"].append(f"{c['domain']}:{ptype}")
            elif need(c["id"], links[ptype]):
                tasks.append((c["id"], ptype, links[ptype], home["id"]))
    log(f"Step 2: {len(tasks)} section pages to fetch")
    run_batch(tasks)

    # 3) posts: revenue-news links first, then latest posts from listing pages; cap 15 per company
    tasks = []
    for c in companies:
        home = page_by_type(con, c["id"], "homepage")
        sources = [home] + [p for p in (page_by_type(con, c["id"], t) for t in ("blog", "press"))
                            if p and p["html_path"]]
        htmls = {src["id"]: _read(src) for src in sources}
        known = {r["url"] for r in con.execute("SELECT url FROM pages WHERE company_id=? AND page_type!='post'",
                                               (c["id"],))}
        chosen = []  # (url, parent_id)
        n_cust = 0

        def take(u, parent):
            nonlocal n_cust
            if u in known or u in [x[0] for x in chosen]:
                return
            if is_customer_story(u):
                if n_cust >= MAX_CUSTOMER_STORIES:
                    return
                n_cust += 1
            chosen.append((u, parent))
        for src in sources:                       # a) strong revenue-news links (news-type URLs only)
            for u in find_revenue_links(htmls[src["id"]], src["url"], c["domain"], STRONG_WORDS):
                take(u, src["id"])
        for src in sources[1:]:                   # b) latest posts per listing page
            for u in find_post_links(htmls[src["id"]], src["url"], c["domain"])[:LATEST_POSTS]:
                take(u, src["id"])
        for src in sources:                       # c) weak links fill what is left
            for u in find_revenue_links(htmls[src["id"]], src["url"], c["domain"], WEAK_WORDS, allow_customer=True):
                take(u, src["id"])
        chosen = chosen[:MAX_EXTRA_PER_COMPANY]
        keep = {u for u, _ in chosen}
        for old in con.execute("SELECT id, url FROM pages WHERE company_id=? AND page_type='post'", (c["id"],)).fetchall():
            if old["url"] not in keep:  # selected by older rules (or a wrong base URL): drop the row
                delete_page(con, old["id"])
        for u, parent in chosen:
            if need(c["id"], u):
                tasks.append((c["id"], "post", u, parent))
    log(f"Step 3: {len(tasks)} posts to fetch")
    run_batch(tasks)
    return stats
