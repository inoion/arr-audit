"""Phase 4: dedupe, review of self claims, excluded-site retry, Wayback dating, final stats, report package.

    python -m src.run_phase4 unique        # data/exports/claims_unique.csv (+ review_input.json for the reviewer)
    python -m src.run_phase4 review        # apply data/review_judgments.json -> self_claims_reviewed.csv, spot_check_20.csv
    python -m src.run_phase4 retry_excluded   # one retry of the 'too little visible text' homepages (documented wait option)
    python -m src.run_phase4 wayback       # first-seen dates for undated verified claims (<= 8 snapshots/page, <= 40 pages)
    python -m src.run_phase4 yc_batches    # YC batch per company from the same public list used in Phase 1 (one fetch)
    python -m src.run_phase4 stats         # final_stats.json / final_stats.csv
    python -m src.run_phase4 report        # report/ package (charts, method note, public claims, headline, drafts)

Nothing here overwrites data/exports/claims.csv (Phase 3 copies are also kept in data/exports/phase3/).
Every web request goes through src.scrapeops_client.fetch (the ScrapeOps API); the key never leaves .env.
Each step is resumable: results are cached in data/ (wayback_cache.json, yc_batches.json, retry_excluded.json).
"""
import argparse
import hashlib
import json
import re
import sys

import pandas as pd

from .config import DATA
from .db import connect, now

EXPORTS = DATA / "exports"
REVIEW_INPUT = DATA / "review_input.json"
JUDGMENTS = DATA / "review_judgments.json"
SPOT_SEED, SPOT_N = 7, 20

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


def norm_sentence(s: str) -> str:
    s = (s or "").replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    s = s.replace("�", "'")
    return re.sub(r"\s+", " ", s).strip().lower()


def claim_key(company_id, sentence) -> str:
    return hashlib.sha1(f"{company_id}|{norm_sentence(sentence)}".encode()).hexdigest()[:12]


def load_claims(con):
    return pd.read_sql_query("""
        SELECT k.*, c.name AS company, c.domain, c.source AS source_list, p.url AS page_url, p.page_type
        FROM claims k JOIN companies c ON c.id=k.company_id JOIN pages p ON p.id=k.page_id
        WHERE c.in_final_list=1 ORDER BY c.id, p.id""", con)


SUBJECT_ORDER = ["quoted_press", "self", "customer", "third_party", "unclear"]


def _slug_words(url):
    return set(re.findall(r"[a-z0-9]+", url.rstrip("/").rsplit("/", 1)[-1].lower()))


def claim_date(g):
    """Page date for a claim seen on several pages. Banners and 'related posts' blocks repeat a claim on older
    posts, so the earliest date is wrong. Use the dated page whose URL slug shares the most words (>= 2) with
    the sentence; if only one page is dated, use it; otherwise no date."""
    dated = g.dropna(subset=["published_date"]).drop_duplicates("page_url")
    if dated.empty:
        return None, None
    words = set(re.findall(r"[a-z0-9]+", norm_sentence(g.iloc[0].raw_text)))
    best = max(dated.itertuples(), key=lambda r: len(_slug_words(r.page_url) & words))
    if len(_slug_words(best.page_url) & words) >= 2:
        return best.published_date, best.page_url
    if len(dated) == 1:
        return dated.iloc[0].published_date, dated.iloc[0].page_url
    return None, None


def unique_claims(con) -> pd.DataFrame:
    """One row per (company, normalised sentence). Flags are OR-ed over the pages it appears on;
    published_date is the earliest page date; page_urls lists every page (';'-joined).
    subject: quoted_press if any copy is quoted_press, else the most common subject."""
    k = load_claims(con)
    k["claim_id"] = [claim_key(c, s) for c, s in zip(k.company_id, k.raw_text)]
    rows = []
    for cid, g in k.groupby("claim_id", sort=False):
        first = g.iloc[0]
        subj = g.subject.value_counts()
        subject = "quoted_press" if "quoted_press" in subj.index else subj.index[0]
        def words(col):
            vals = [w for v in g[col].dropna() for w in v.split("; ")]
            return "; ".join(dict.fromkeys(vals)) or None
        date, date_page = claim_date(g)
        rows.append({
            "claim_id": cid, "company_id": first.company_id, "company": first.company, "domain": first.domain,
            "source_list": first.source_list, "sentence": first.raw_text, "matched_pattern": first.matched_pattern,
            "amount_text": first.amount_text, "subject": subject,
            "subjects_seen": ";".join(f"{s}:{n}" for s, n in subj.items()),
            "has_definition": int(g.has_definition.max()), "has_period": int(g.has_period.max()),
            "has_source": int(g.has_source.max()),
            "definition_words": words("definition_words"), "period_words": words("period_words"),
            "source_words": words("source_words"), "press_words": words("press_words"),
            "published_date": date, "date_page": date_page,
            "n_pages": g.page_id.nunique(), "page_url": first.page_url,
            "page_urls": ";".join(dict.fromkeys(g.page_url)), "context": first.context,
        })
    return pd.DataFrame(rows)


def cmd_unique():
    con = connect()
    u = unique_claims(con)
    EXPORTS.mkdir(parents=True, exist_ok=True)
    u.drop(columns=["context"]).to_csv(EXPORTS / "claims_unique.csv", index=False, encoding="utf-8")
    selfish = u[u.subject.isin(["self", "quoted_press"])]
    REVIEW_INPUT.write_text(json.dumps(selfish[["claim_id", "company", "domain", "subject", "sentence", "context",
                                                "amount_text", "definition_words", "period_words", "source_words",
                                                "press_words", "page_url"]].to_dict("records"), indent=1,
                                       ensure_ascii=False), encoding="utf-8")
    print(f"unique claims {len(u)} (from {len(load_claims(con))} raw); by subject {u.subject.value_counts().to_dict()}")
    print(f"self {int((u.subject == 'self').sum())} in {u[u.subject == 'self'].company_id.nunique()} companies; "
          f"quoted_press {int((u.subject == 'quoted_press').sum())}")


REVIEW_COLS = ["is_own_company_revenue", "metric_type", "is_current_or_past_actual", "gives_definition",
               "definition_words_review", "gives_period", "period_words_review", "gives_source", "source_words_review",
               "revenue_usd", "rejection_reason", "note"]


def reviewed(con=None) -> pd.DataFrame:
    """Unique self / quoted_press claims joined with the judgments in data/review_judgments.json.
    The judgments were written by Claude (LLM review) after reading each sentence with its surrounding text.
    Rows without a judgment get is_own_company_revenue='not_reviewed'."""
    con = con or connect()
    u = unique_claims(con)
    u = u[u.subject.isin(["self", "quoted_press"])].copy()
    j = json.loads(JUDGMENTS.read_text(encoding="utf-8")) if JUDGMENTS.exists() else {}
    def pick(cid, key, auto=None, flag=None):
        r = j.get(cid)
        if not r:
            return "not_reviewed" if key == "is_own_company_revenue" else None
        if flag:  # matching words: reviewer's evidence, else the regex words when the reviewer said yes
            return r.get(key) or (auto if r.get(flag) == "yes" else None)
        return r.get(key)
    u["is_own_company_revenue"] = [pick(c, "is_own_company_revenue") for c in u.claim_id]
    for k in ["metric_type", "is_current_or_past_actual", "gives_definition", "gives_period", "gives_source",
              "revenue_usd", "rejection_reason", "note"]:
        u[k] = [pick(c, k) for c in u.claim_id]
    for f, auto in [("definition", "definition_words"), ("period", "period_words"), ("source", "source_words")]:
        u[f"{f}_words_review"] = [pick(c, f"{f}_evidence", a, f"gives_{f}") for c, a in zip(u.claim_id, u[auto])]
    return u


def cmd_review():
    con = connect()
    u = reviewed(con)
    first = ["claim_id", "company", "domain", "sentence", "page_url"] + REVIEW_COLS
    u = u[first + [c for c in u.columns if c not in first and c != "context"]]
    u.to_csv(EXPORTS / "self_claims_reviewed.csv", index=False, encoding="utf-8")
    spot = u[u.is_own_company_revenue != "not_reviewed"].sample(n=min(SPOT_N, len(u)), random_state=SPOT_SEED)
    spot = spot.assign(verdict=lambda d: d.is_own_company_revenue + " | " + d.metric_type.fillna("") + " | def "
                       + d.gives_definition.fillna("") + ", period " + d.gives_period.fillna("") + ", source "
                       + d.gives_source.fillna("") + (" | " + d.rejection_reason.fillna("")).where(
                           d.rejection_reason.notna(), ""), human_verdict="")
    spot[["claim_id", "company", "sentence", "page_url", "verdict", "note", "human_verdict"]].to_csv(
        EXPORTS / "spot_check_20.csv", index=False, encoding="utf-8")
    c = u.is_own_company_revenue.value_counts().to_dict()
    print(f"reviewed rows {len(u)}: {c}")
    print("rejection reasons:", u[u.is_own_company_revenue == "no"].rejection_reason.value_counts().to_dict())
    print(f"spot check: {len(spot)} rows, pandas sample random_state={SPOT_SEED}")


# ---- Step 3: excluded sites ------------------------------------------------------------
RETRY_FILE = DATA / "retry_excluded.json"
# Documented in https://scrapeops.io/docs/web-scraping-proxy-api-aggregator/advanced-functionality/functionality-list/
# ("wait: Tell headless browser to wait a specific period of time before returning response. Example: wait=3000")
# and the Headless Browser page (render_js=true, 10 API credits). Not tried in Phase 3.
WAIT_OPTS = {"render_js": "true", "wait": "5000"}
EXCLUDED = "excluded: JS-only or blocked"


def cmd_retry_excluded():
    from .config import get_api_key, paid_fetch_cap
    from .crawl import crawl
    from .db import page_by_type, paid_attempts_used, save_page
    from .extract import extract_all
    from .scrapeops_client import LADDER, _is_good, _label, fetch, reset_run_counters, set_paid_base
    get_api_key()
    con = connect()
    done = json.loads(RETRY_FILE.read_text()) if RETRY_FILE.exists() else {}
    rows = con.execute("""SELECT * FROM companies WHERE in_final_list=1 AND
                          (dead_reason LIKE '%too little visible text%' OR list_status='excluded')""").fetchall()
    todo = [r for r in rows if str(r["id"]) not in done]
    left = paid_fetch_cap() - paid_attempts_used(con)
    print(f"{len(rows)} 'too little visible text' sites; {len(todo)} not yet retried; paid budget left {left}")
    if len(todo) > left:
        sys.exit("not enough paid budget; nothing retried")
    recovered = []
    for c in todo:
        url = f"https://{c['domain']}/"
        r = fetch(url, **WAIT_OPTS)
        good = _is_good(r)
        r["attempts"] = [f"{_label(WAIT_OPTS)}->{r['status_code']}"]
        r["paid_attempts"] = 1
        if not good:
            r["ok"], r["error"] = False, (r["error"] or "") + " too little visible text (render_js+wait retry)"
        save_page(con, c["id"], "homepage", url, r)
        done[str(c["id"])] = {"domain": c["domain"], "status": r["status_code"], "recovered": good, "at": now()}
        if good:
            con.execute("UPDATE companies SET list_status='ok', dead_reason=NULL WHERE id=?", (c["id"],))
            recovered.append(c["id"])
        else:
            con.execute("UPDATE companies SET list_status='excluded', dead_reason=? WHERE id=?",
                        (f"{EXCLUDED}: too little visible text after basic, render_js, bypass and render_js+wait",
                         c["id"]))
        con.commit()
        RETRY_FILE.write_text(json.dumps(done, indent=1))
        print(f"  {c['domain']}: {'RECOVERED' if good else 'still excluded'} ({r['attempts'][0]})")
    if recovered:  # crawl the rest of each recovered site with the same documented option as the paid step
        saved = LADDER[:]
        LADDER[:] = [{}, WAIT_OPTS]
        try:
            set_paid_base(paid_attempts_used(con))
            reset_run_counters()
            rows = con.execute(f"SELECT * FROM companies WHERE id IN ({','.join('?' * len(recovered))})",
                               recovered).fetchall()
            st = crawl(con, rows, log=lambda m: None)
            print(f"  crawl of recovered sites: pages {st['attempted']}, ok {st['ok']}, paid {st['paid_attempts']}")
        finally:
            LADDER[:] = saved
        extract_all(con, recovered)
    print(f"recovered {len(recovered)}; excluded {sum(1 for v in done.values() if not v['recovered'])}")


# ---- Step 4: Wayback first-seen dates ---------------------------------------------------
WAYBACK_FILE = DATA / "wayback_cache.json"
MAX_SNAPSHOTS, MAX_PAGES = 8, 40
CDX = "http://web.archive.org/cdx/search/cdx"


def needle(sentence, amount_text):
    """Text that must be in a snapshot: 30 characters of the claim sentence starting at its first money
    amount (normalised), else 40 characters from the middle of the sentence. A phrase, not a bare amount,
    so another "$100M" elsewhere on a listing page does not count."""
    s = norm_sentence(sentence)
    m = re.search(r"[$€£]\s?\d", s)
    if m:
        return s[m.start():m.start() + 30].strip()
    k = len(s) // 3
    return s[k:k + 40].strip()


def _snapshot_has(url, ts, needles, cache):
    """Fetch one archived copy (raw, 'id_' form) through ScrapeOps; the normalised text is cached so needles can
    change without new requests. Text is built the same way as in extraction (extract.paragraphs)."""
    from .extract import paragraphs
    from .scrapeops_client import fetch
    key = f"{ts}"
    if key not in cache["snapshots"]:
        r = fetch(f"https://web.archive.org/web/{ts}id_/{url}")
        if r["status_code"] != 200 or not r["html"]:
            cache["snapshots"][key] = {"_error": str(r["status_code"])}
        else:
            cache["snapshots"][key] = {"text": norm_sentence(" ".join(paragraphs(r["html"])[0]))}
    got = cache["snapshots"][key]
    if "_error" in got:
        return got
    return {n: n in got["text"] for n in needles}


def _first_seen(url, needles, cache):
    """Binary search (oldest..newest snapshot list, one per distinct content digest) for the earliest snapshot
    holding each needle, at most MAX_SNAPSHOTS fetches for the page. Assumes that once the text appears it stays.
    Returns {needle: (date or None, note)}."""
    from .scrapeops_client import fetch
    if "cdx" not in cache:
        r = fetch(f"{CDX}?url={url}&output=json&fl=timestamp&filter=statuscode:200&collapse=digest")
        try:
            rows = json.loads(r["html"]) if r["status_code"] == 200 and r["html"] else []
            cache["cdx"] = [x[0] for x in rows[1:]]
        except ValueError:
            cache["cdx"] = []
            cache["cdx_error"] = f"HTTP {r['status_code']}"
    snaps = cache["cdx"]
    out = {}
    budget = lambda: MAX_SNAPSHOTS - len(cache["snapshots"])
    for n in needles:
        if not snaps:
            out[n] = (None, "no archived snapshot" + (f" ({cache.get('cdx_error')})" if cache.get("cdx_error") else ""))
            continue
        if budget() <= 0 and str(snaps[-1]) not in cache["snapshots"]:
            out[n] = (None, "snapshot budget used up")
            continue
        last = _snapshot_has(url, snaps[-1], needles, cache)
        if not last.get(n):
            out[n] = (None, "text not in the newest snapshot" if "_error" not in last else
                      f"newest snapshot failed ({last['_error']})")
            continue
        lo, hi = 0, len(snaps) - 1  # snaps[hi] holds the text
        while lo < hi and (budget() > 0 or str(snaps[(lo + hi) // 2]) in cache["snapshots"]):
            mid = (lo + hi) // 2
            got = _snapshot_has(url, snaps[mid], needles, cache)
            if got.get(n):
                hi = mid
            elif "_error" in got:
                break
            else:
                lo = mid + 1
        exact = lo == hi
        d = snaps[hi]
        note = (f"earliest of {len(snaps)} snapshots" if hi == 0 else
                f"first snapshot holding the text ({len(snaps)} snapshots)") if exact else \
            f"upper bound: search stopped after {MAX_SNAPSHOTS} snapshots ({len(snaps)} snapshots)"
        out[n] = (f"{d[:4]}-{d[4:6]}-{d[6:8]}", note)
    return out


def cmd_wayback():
    from concurrent.futures import ThreadPoolExecutor
    from .config import get_api_key
    get_api_key()
    con = connect()
    u = reviewed(con)
    v = u[(u.is_own_company_revenue == "yes") & u.published_date.isna()].copy()
    v["needle"] = [needle(s, a) for s, a in zip(v.sentence, v.amount_text)]
    pages = con.execute("SELECT url, page_type FROM pages").fetchall()
    ptype = {r["url"]: r["page_type"] for r in pages}
    # page order: one page per company first (round robin), pages with a $ amount and article pages first
    v["has_amt"] = v.amount_text.notna()
    v["is_post"] = v.page_url.map(lambda x: ptype.get(x) == "post")
    v = v.sort_values(["has_amt", "is_post"], ascending=False)
    order, seen = [], set()
    for rnd in range(50):
        for dom, g in v.groupby("domain", sort=False):
            pl = list(dict.fromkeys(g.page_url))
            if rnd < len(pl) and pl[rnd] not in seen:
                order.append(pl[rnd]); seen.add(pl[rnd])
    pages_sel = order[:MAX_PAGES]
    cache = json.loads(WAYBACK_FILE.read_text()) if WAYBACK_FILE.exists() else {}
    print(f"undated verified claims {len(v)} on {len(order)} pages; checking {len(pages_sel)} pages")

    def work(url):
        c = cache.setdefault(url, {"snapshots": {}})
        needles = list(dict.fromkeys(v[v.page_url == url].needle))
        try:
            res = _first_seen(url, needles, c)
        except Exception as e:  # keep going; reported per page
            res = {n: (None, f"error {type(e).__name__}") for n in needles}
        c["result"] = res
        return url, res
    with ThreadPoolExecutor(max_workers=20) as ex:
        for url, res in ex.map(work, pages_sel):
            for n, (d, note) in res.items():
                print(f"  {d or '-':10} {note[:60]:60} {url[:70]} [{n[:20]}]")
    WAYBACK_FILE.write_text(json.dumps(cache, indent=1))
    fetched = sum(len(c["snapshots"]) + 1 for c in cache.values())
    print(f"requests through ScrapeOps (CDX + snapshots): {fetched}")


def wayback_dates(df):
    """Attach first_seen_wayback / wayback_note to reviewed claims (by page_url + needle)."""
    cache = json.loads(WAYBACK_FILE.read_text()) if WAYBACK_FILE.exists() else {}
    fs, notes = [], []
    for url, s, a in zip(df.page_url, df.sentence, df.amount_text):
        r = (cache.get(url, {}).get("result") or {}).get(needle(s, a))
        fs.append(r[0] if r else None)
        notes.append(r[1] if r else None)
    return df.assign(first_seen_wayback=fs, wayback_note=notes)


# ---- YC batch (for the split by batch year) ----------------------------------------------
YC_FILE = DATA / "yc_batches.json"
YC_URL = "https://yc-oss.github.io/api/tags/ai.json"  # same public list used to build the YC part in Phase 1


def cmd_yc_batches():
    """One request (through ScrapeOps) for the YC list; stores {domain: batch} e.g. 'Summer 2024'."""
    from .config import get_api_key
    from .scrapeops_client import fetch
    from .text import norm_domain
    get_api_key()
    r = fetch(YC_URL)
    if r["status_code"] != 200:
        sys.exit(f"YC list fetch failed: {r['status_code']}")
    data = json.loads(r["html"])
    out = {norm_domain(c["website"]): c.get("batch") for c in data if c.get("website")}
    YC_FILE.write_text(json.dumps(out, indent=0))
    print(f"YC list: {len(data)} companies, {sum(1 for v in out.values() if v)} with a batch")


def batch_year(batch):
    if not isinstance(batch, str):
        return None
    m = re.search(r"(20\d\d|19\d\d)", batch or "")
    if m:
        return int(m.group(1))
    m = re.fullmatch(r"([WSFX])(\d\d)", (batch or "").strip())  # short form like 'W24'
    return 2000 + int(m.group(2)) if m else None


# ---- Step 5: final numbers ---------------------------------------------------------------
LISTS = {"yc": "YC", "bessemer_ai100": "Bessemer AI100", "forbes_ai50": "Forbes AI 50", "a16z_top100": "a16z Top 100"}
METRIC_LABEL = {"ARR": "ARR", "run_rate": "Run rate", "annualized_revenue": "Annualized revenue", "revenue": "Revenue"}


def companies_frame(con):
    comp = pd.read_sql_query("SELECT * FROM companies WHERE in_final_list=1", con)
    home = pd.read_sql_query("SELECT company_id, html_path FROM pages WHERE page_type='homepage'", con)
    has_home = set(home[home.html_path.notna()].company_id)
    def status(r):
        if r["list_status"] == "excluded":
            return "excluded"
        if r["list_status"] == "dead":
            return "dead"
        return "ok" if r["id"] in has_home else "homepage_failed"
    comp["status"] = comp.apply(status, axis=1)
    yc = json.loads(YC_FILE.read_text()) if YC_FILE.exists() else {}
    comp["yc_batch"] = comp.domain.map(lambda d: yc.get(d))
    comp["yc_batch_year"] = comp.yc_batch.map(batch_year)
    return comp


def pct(n, d):
    return round(100 * n / d, 1) if d else None


CALENDAR = re.compile(r"\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\b|\b20\d\d\b|\bQ[1-4]\b|fiscal|as of",
                      re.I)


def final_claims(con=None):
    """Reviewed rows plus date and date method (page date first, else Wayback first-seen).
    period_calendar: the reviewer's period evidence names a month, year, quarter, fiscal year or 'as of'
    (stricter than gives_period, which also accepts relative windows such as 'since our Series B')."""
    u = wayback_dates(reviewed(con))
    u["period_calendar"] = [(g == "yes") and bool(CALENDAR.search(w or "")) for g, w in
                            zip(u.gives_period, u.period_words_review)]
    u["date"] = u.published_date.where(u.published_date.notna(), u.first_seen_wayback)
    u["date_method"] = ["page_date" if isinstance(p, str) else ("wayback_first_seen" if isinstance(w, str) else None)
                        for p, w in zip(u.published_date, u.first_seen_wayback)]
    return u


def company_block(comp_ok, acc):
    """Company-level numbers for one set of accepted claims."""
    den = len(comp_ok)
    acc = acc[acc.company_id.isin(set(comp_ok.id))]
    cos = sorted(set(acc.company_id))
    g = acc.groupby("company_id")
    anyyes = lambda col: {c for c, s in g[col] if (s == "yes").any()}
    d, p, s = anyyes("gives_definition"), anyyes("gives_period"), anyyes("gives_source")
    cal = {c for c, x in g["period_calendar"] if x.any()}
    n = len(cos)
    none = [c for c in cos if c not in d | p | s]
    usd = set(acc[acc.revenue_usd.notna()].company_id)
    metric = {METRIC_LABEL.get(m, m): len(set(acc[acc.metric_type == m].company_id)) for m in METRIC_LABEL}
    return {
        "denominator_companies_crawled_ok": den,
        "companies_with_verified_own_revenue_claim": {"count": n, "pct": pct(n, den)},
        "of_which_with_a_dollar_revenue_figure": {"count": len(usd), "pct_of_denominator": pct(len(usd), den)},
        "of_which_give_definition": {"count": len(d), "pct_of_claimers": pct(len(d), n)},
        "of_which_give_period": {"count": len(p), "pct_of_claimers": pct(len(p), n)},
        "of_which_give_period_as_calendar_date_or_as_of": {"count": len(cal), "pct_of_claimers": pct(len(cal), n)},
        "of_which_give_source": {"count": len(s), "pct_of_claimers": pct(len(s), n)},
        "of_which_give_none_of_the_three": {"count": len(none), "pct_of_claimers": pct(len(none), n)},
        "companies_by_metric_used (a company can use several)": metric,
        "companies_using_only_ARR": len({c for c, m in g["metric_type"] if set(m) == {"ARR"}}),
        "companies_using_run_rate_or_annualized": len(set(acc[acc.metric_type.isin(["run_rate", "annualized_revenue"])].company_id)),
    }


def cmd_stats():
    con = connect()
    comp = companies_frame(con)
    ok = comp[comp.status == "ok"]
    u = final_claims(con)
    acc = u[u.is_own_company_revenue == "yes"]
    upper = u[u.is_own_company_revenue.isin(["yes", "unsure"])]
    excluded = comp[comp.status == "excluded"]
    retry = json.loads(RETRY_FILE.read_text()) if RETRY_FILE.exists() else {}
    stats = {
        "generated_at": now(),
        "notes": [
            "Denominator = companies whose homepage was fetched with readable text (crawled OK). Dead/parked and "
            "'excluded: JS-only or blocked' sites are not in it.",
            "Verified = Claude's review said is_own_company_revenue=yes after reading the sentence and its context "
            "(LLM review; a 20-row human spot check is pending). Upper bound also counts 'unsure'.",
            "Company counts are over unique claims (same sentence on several pages counted once).",
            "gives_period counts relative windows too ('since our Series B', 'this week'); the stricter "
            "'calendar date or as of' needs a month, year, quarter, fiscal year or 'as of' tied to the figure.",
            "Definition: Higgsfield states its own method (last 4 weeks x 13); MarqVision's is a generic textbook "
            "line ('ARR converts the revenue of a subscription service to an annual figure').",
        ],
        "companies_in_final_list": len(comp),
        "status_counts": comp.status.value_counts().to_dict(),
        "dead_or_parked": int((comp.status == "dead").sum()),
        "excluded_js_only_or_blocked": {"count": len(excluded), "domains": sorted(excluded.domain),
                                        "retried_with": WAIT_OPTS, "retried": len(retry),
                                        "recovered": sorted(v["domain"] for v in retry.values() if v["recovered"])},
        "verified": company_block(ok, acc),
        "upper_bound_including_unsure": company_block(ok, upper),
        "claims": {
            "raw_claim_rows": int(con.execute("SELECT COUNT(*) FROM claims k JOIN companies c ON c.id=k.company_id "
                                              "WHERE c.in_final_list=1").fetchone()[0]),
            "unique_claims": len(unique_claims(con)),
            "unique_self_or_quoted_press_reviewed": len(u),
            "review": u.is_own_company_revenue.value_counts().to_dict(),
            "rejection_reasons": u[u.is_own_company_revenue == "no"].rejection_reason.value_counts().to_dict(),
            "accepted_claims": len(acc),
            "accepted_by_metric": {METRIC_LABEL.get(k, k): int(v) for k, v in acc.metric_type.value_counts().items()},
            "accepted_with_definition": int((acc.gives_definition == "yes").sum()),
            "accepted_with_period": int((acc.gives_period == "yes").sum()),
            "accepted_with_calendar_period": int(acc.period_calendar.sum()),
            "accepted_with_source": int((acc.gives_source == "yes").sum()),
            "accepted_with_dollar_figure": int(acc.revenue_usd.notna().sum()),
            "dating": {"page_date": int((acc.date_method == "page_date").sum()),
                       "wayback_first_seen": int((acc.date_method == "wayback_first_seen").sum()),
                       "undated": int(acc.date_method.isna().sum()),
                       "undated_note": "undated rows are mostly listing/home/about pages (page date is only read on posts); "
                                       "Wayback was tried on every undated page (17 pages, under the 40-page cap)"},
        },
        "by_source_list": {},
        "yc_by_batch_year": {},
    }
    for key, label in LISTS.items():
        sub = ok[ok.source.str.split(";").map(lambda s: key in s)]
        b = company_block(sub, acc)
        stats["by_source_list"][label] = {"crawled_ok": len(sub),
                                          "verified_companies": b["companies_with_verified_own_revenue_claim"],
                                          "give_definition": b["of_which_give_definition"]["count"],
                                          "give_period": b["of_which_give_period"]["count"],
                                          "give_source": b["of_which_give_source"]["count"]}
    yc = ok[ok.source.str.split(";").map(lambda s: "yc" in s)]
    stats["yc_batch_coverage"] = {"yc_crawled_ok": len(yc), "with_batch": int(yc.yc_batch_year.notna().sum())}
    for y, sub in yc.dropna(subset=["yc_batch_year"]).groupby("yc_batch_year"):
        b = company_block(sub, acc)["companies_with_verified_own_revenue_claim"]
        stats["yc_by_batch_year"][str(int(y))] = {"crawled_ok": len(sub), "verified_companies": b["count"], "pct": b["pct"]}
    (EXPORTS / "final_stats.json").write_text(json.dumps(stats, indent=2, default=str), encoding="utf-8")

    flat = []
    def walk(prefix, v):
        if isinstance(v, dict):
            for k, x in v.items():
                walk(f"{prefix}.{k}" if prefix else k, x)
        elif isinstance(v, list):
            flat.append((prefix, "; ".join(map(str, v))))
        else:
            flat.append((prefix, v))
    walk("", stats)
    pd.DataFrame(flat, columns=["metric", "value"]).to_csv(EXPORTS / "final_stats.csv", index=False, encoding="utf-8")
    print(json.dumps({k: stats[k] for k in ["status_counts", "verified", "upper_bound_including_unsure", "claims",
                                              "by_source_list"]}, indent=1, default=str))
    print(json.dumps(stats["yc_by_batch_year"]))


# ---- Step 6: report package (data parts; the .md texts are written by hand from final_stats.json) -------
REPORT = DATA.parent / "report"
INK, INK2, GRID, BLUE, PALE = "#191919", "#666666", "#e6e6e6", "#257de0", "#cce3fd"


def _fmt_usd(v):
    return f"${v / 1e9:.1f}B" if v >= 1e9 else f"${v / 1e6:g}M" if v >= 1e6 else f"${v / 1e3:g}K"


def _style(ax):
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    ax.spines["bottom"].set_color(GRID)
    ax.tick_params(colors=INK2, labelsize=15, length=0)
    ax.xaxis.grid(True, color=GRID, linewidth=1)
    ax.set_axisbelow(True)


def _hbar(ax, labels, values, texts, xmax):
    y = range(len(labels))[::-1]
    ax.barh(list(y), values, color=BLUE, height=0.6)
    ax.set_yticks(list(y), labels, fontsize=16, color=INK)
    for yi, v, t in zip(y, values, texts):
        ax.text(v + xmax * 0.015, yi, t, va="center", fontsize=15, color=INK)
    ax.set_xlim(0, xmax * 1.25)


def cmd_report():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({"font.family": "DejaVu Sans", "figure.facecolor": "white"})
    st = json.loads((EXPORTS / "final_stats.json").read_text(encoding="utf-8"))
    v = st["verified"]
    con = connect()
    u = final_claims(con)
    acc = u[u.is_own_company_revenue == "yes"].copy()
    (REPORT / "charts").mkdir(parents=True, exist_ok=True)
    den, n = v["denominator_companies_crawled_ok"], v["companies_with_verified_own_revenue_claim"]["count"]

    # Chart 1: share that state own revenue + what those claims disclose
    fig, (a1, a2) = plt.subplots(2, 1, figsize=(10.8, 12), gridspec_kw={"height_ratios": [0.55, 2.6]})
    fig.suptitle("Few AI company websites state their own revenue,\nand almost none say how it is calculated",
                 fontsize=24, color=INK, x=0.04, ha="left", y=0.985, fontweight="bold")
    a1.barh([0], [100], color=PALE, height=0.5)
    a1.barh([0], [100 * n / den], color=BLUE, height=0.5)
    a1.set_yticks([]); a1.set_xlim(0, 100); _style(a1)
    a1.set_xticks([0, 25, 50, 75, 100], ["0%", "25%", "50%", "75%", "100%"])
    a1.set_title(f"{n} of {den} crawled websites ({100 * n / den:.1f}%)\nstate their own revenue",
                 fontsize=17, color=INK, loc="left", pad=12)
    rows = [("Give a period (any)", v["of_which_give_period"]["count"]),
            ("Give a calendar date or 'as of'", v["of_which_give_period_as_calendar_date_or_as_of"]["count"]),
            ("Define the figure", v["of_which_give_definition"]["count"]),
            ("Cite a source", v["of_which_give_source"]["count"]),
            ("None of the three", v["of_which_give_none_of_the_three"]["count"])]
    _style(a2)
    _hbar(a2, [r[0] for r in rows], [r[1] for r in rows], [f"{r[1]} of {n}" for r in rows], n)
    a2.set_title(f"What the {n} companies' own revenue claims disclose", fontsize=17, color=INK, loc="left", pad=12)
    a2.set_xlabel("Companies", fontsize=15, color=INK2)
    fig.text(0.04, 0.01, "Own websites only: homepage, linked pages, up to 15 blog/press posts per company. "
             "Claims reviewed by an LLM;\na 20-row human spot check is pending. Source: arr-audit final_stats.json.",
             fontsize=12, color=INK2)
    fig.tight_layout(rect=(0, 0.05, 1, 0.92))
    fig.savefig(REPORT / "charts" / "1_share_and_disclosure.png", dpi=110)
    plt.close(fig)

    # Chart 2: metric type used (companies; a company can use several)
    m = v["companies_by_metric_used (a company can use several)"]
    order = ["ARR", "Run rate", "Annualized revenue", "Revenue"]
    labels = {"Revenue": "Plain revenue"}
    fig, ax = plt.subplots(figsize=(10.8, 7.5))
    fig.suptitle("Which revenue word do they use?", fontsize=24, color=INK, x=0.04, ha="left", fontweight="bold")
    _style(ax)
    _hbar(ax, [labels.get(k, k) for k in order], [m[k] for k in order], [f"{m[k]} of {n}" for k in order], n)
    ax.set_title(f"Companies with a verified own-revenue claim (n = {n}).\nA company can use more than one term.",
                 fontsize=14, color=INK2, loc="left", pad=10)
    ax.set_xlabel("Companies", fontsize=15, color=INK2)
    fig.text(0.04, 0.02, "Run rate and annualized revenue extrapolate a short period; ARR is usually\n"
             "contracted subscriptions. Source: arr-audit.", fontsize=12, color=INK2)
    fig.tight_layout(rect=(0, 0.07, 1, 0.95))
    fig.savefig(REPORT / "charts" / "2_metric_type.png", dpi=110)
    plt.close(fig)

    # Chart 3: top 15 own-revenue claims by amount (largest figure per company)
    acc["_m"] = acc.date_method.map({"page_date": 0, "wayback_first_seen": 1}).fillna(2)
    top = (acc.dropna(subset=["revenue_usd"]).sort_values(["revenue_usd", "_m", "date"], ascending=[False, True, True])
           .drop_duplicates("company_id").head(15))
    fig, ax = plt.subplots(figsize=(10.8, 12))
    fig.suptitle("Largest own-revenue figures stated on\ncompany websites (top 15)", fontsize=24, color=INK,
                 x=0.04, ha="left", fontweight="bold")
    _style(ax)
    metric_short = {"ARR": "ARR", "run_rate": "run rate", "annualized_revenue": "annualized", "revenue": "revenue"}
    vals = (top.revenue_usd / 1e6).tolist()
    _hbar(ax, top.company.tolist(), vals,
          [f"{_fmt_usd(x)} {metric_short.get(t, t)}" for x, t in zip(top.revenue_usd, top.metric_type)], max(vals))
    ax.set_xlabel("Stated figure, $ millions", fontsize=15, color=INK2)
    ax.set_title("As stated by each company; not verified revenue.\nMetrics differ (see labels).",
                 fontsize=14, color=INK2, loc="left", pad=10)
    fig.text(0.04, 0.01, "One figure per company (its largest). Sentences, dates and URLs: report/top15_sources.csv",
             fontsize=12, color=INK2)
    fig.tight_layout(rect=(0, 0.03, 1, 0.93))
    fig.savefig(REPORT / "charts" / "3_top15_by_amount.png", dpi=110)
    plt.close(fig)
    top.assign(stated_usd=top.revenue_usd.map(_fmt_usd))[
        ["company", "domain", "stated_usd", "metric_type", "sentence", "page_url", "date", "date_method"]
    ].to_csv(REPORT / "top15_sources.csv", index=False, encoding="utf-8")

    # claims_public.csv: verified own-revenue claims only
    cut = lambda s: s if len(s) < 300 else s[:296].rsplit(" ", 1)[0] + " ..."
    pub = acc.assign(sentence=acc.sentence.map(cut))
    pub = pub.rename(columns={"gives_definition": "gives_definition", "gives_period": "gives_period"})
    pub[["company", "domain", "sentence", "page_url", "metric_type", "gives_definition", "gives_period",
         "gives_source", "date", "date_method"]].sort_values(["company", "date"]).to_csv(
        REPORT / "claims_public.csv", index=False, encoding="utf-8")
    print(f"report data written: charts 3, claims_public {len(pub)} rows, top15 {len(top)}")
    print(top[["company", "revenue_usd", "metric_type", "date", "date_method"]].to_string())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd")
    a = ap.parse_args()
    fn = globals().get(f"cmd_{a.cmd}")
    if not fn:
        sys.exit(f"unknown command {a.cmd}")
    fn()


if __name__ == "__main__":
    main()
