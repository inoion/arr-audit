"""Phase 6: final checks before publishing. Writes v3 files; earlier exports are not touched.

    python -m src.run_phase6 archive   # copy the Phase 5 report/final texts, charts and claims_public.csv to report/final/archive_v2/
    python -m src.run_phase6 gamma     # print Gamma's stored markup around "Annual recurring revenue"
    python -m src.run_phase6 stats     # strict period rule + Gamma decision -> final_stats_v3.json/.csv, claims_reviewed_v3.csv,
                                       #   period_strict_v3.csv
    python -m src.run_phase6 check     # data/exports/company_check_<n>.csv
    python -m src.run_phase6 charts    # report/final/charts (from v3)
    python -m src.run_phase6 package   # report/final/claims_public.csv + data copies (from v3)
    python -m src.build_texts          # report/final/*.md from final_stats_v3.json

Period rules
  Phase 5 ("lenient calendar"): the reviewer said a period is given (gives_period = yes) AND the reviewer's
    period_evidence text matches run_phase4.CALENDAR (month name, any 20xx year, Q1-Q4, "fiscal", "as of").
    period_evidence could be a page date, a listing date or a byline, so those counted.
  Phase 6 ("strict"): a figure claim counts only if its own sentence, or the block-level paragraph that holds it in
    the stored HTML, contains a calendar date, a month (with or without year), a year tied to the figure
    ("in/of/by/ended/closed/since ... 20xx"), a quarter or fiscal year with a year, or "as of".
    Not counted: page metadata, listing dates, bylines and headers (they sit in other HTML blocks), a date glued to the
    next word with no space ("June 30, 2025MarqVision...", a listing card), and a date right after "Published",
    "Updated" or "Posted".
"""
import json
import re
import shutil
import sys

import pandas as pd

from . import run_phase4 as p4
from . import run_phase5 as p5
from .crawl import read_html
from .db import connect
from .extract import MONTHS, paragraphs, sentences

EXPORTS = p5.EXPORTS
FINAL = p5.FINAL
ARCHIVE = FINAL / "archive_v2"
GAMMA_ID = "07b81853d362"

# ---- Gamma ----------------------------------------------------------------------------------------
# Stored HTML of https://gamma.app/about (page 838): the "Annual recurring revenue / 100M" card holds an
# <svg data-icon="dollar-sign" aria-hidden="true"> icon (Font Awesome) as a separate element; the next card,
# "Users / 100M", holds a "user" icon. No text "$", no CSS pseudo-element content, no image alt.
# Rule given for Phase 6: a currency symbol in the markup, as a separate element, counts -> figure, USD 100M.
GAMMA_OVERRIDE = {"claim_type": "figure", "currency": "USD", "revenue_usd": 100e6, "native_amount": 100e6,
                  "metric_type": "ARR",
                  "note": "Phase 6: counted as a figure. The amount '100M' sits in a card whose currency is shown "
                          "by a separate dollar-sign SVG icon (aria-hidden); no text '$' in the markup."}


def gamma_markup():
    con = connect()
    rows = con.execute("SELECT p.id, p.url, p.html_path FROM pages p JOIN companies c ON c.id=p.company_id "
                       "WHERE c.name LIKE 'Gamma%' AND p.html_path IS NOT NULL").fetchall()
    out = []
    for pid, url, hp in rows:
        h = read_html(hp)
        for m in re.finditer(r"<p[^>]*>Annual recurring revenue</p>", h):
            block = h[max(0, h.rfind("<div class=", 0, m.start() - 2600)):m.end() + 200]
            card = h[h.rfind("<svg", 0, m.start()):m.end() + 80]
            out.append({"page_id": pid, "url": url,
                        "svg_icon": (re.search(r'data-icon="([^"]+)"', card) or [None, None])[1],
                        "aria_hidden": 'aria-hidden="true"' in card[:200],
                        "text_dollar_in_card": bool(re.search(r">\s*\$", card)),
                        "css_content_dollar": bool(re.search(r"content:\s*['\"]\\?\$", h)),
                        "img_alt_dollar": bool(re.search(r"<img[^>]*alt=\"[^\"]*(\$|dollar|usd)", h, re.I)),
                        "card": re.sub(r'<path[^>]*>', "<path .../>", card)})
    return out


def cmd_gamma():
    for r in gamma_markup():
        print(json.dumps(r, indent=1))


def reviewed_v3(con=None):
    u = _orig_reviewed_v2(con)
    m = u.claim_id == GAMMA_ID
    for k, v in GAMMA_OVERRIDE.items():
        u.loc[m, k] = v
    u.loc[m, "group_id"] = [f"{c}|ARR|USD|100000000" for c in u.loc[m, "company_id"]]
    return u


_orig_reviewed_v2 = p5.reviewed_v2


# ---- strict period ---------------------------------------------------------------------------------
STRICT = re.compile(  # dates, months, quarters, fiscal years, "as of": claim sentence or its paragraph
    rf"\bas of\b"
    rf"|\b(?:{MONTHS})\b\.?(?:\s+\d{{1,2}}(?!\d)(?:st|nd|rd|th)?)?,?(?:\s+20[0-3]\d\b)?"
    r"|\b(?:Q[1-4]|H[12])\s*'?(?:20)?\d\d\b|\b(?:FY|fiscal(?: year)?)\s?'?\d{2,4}\b"
    r"|\b20\d\d-[01]\d-[0-3]\d\b", re.I)
YEAR = re.compile(  # a bare year tied to the figure: claim sentence only
    r"\b(?:in|of|by|end of|ended|closed|during|through|for|early|late|mid|throughout)[- ]20[0-3]\d\b", re.I)
NOT_FIGURE_DATE = re.compile(r"(?:found|launch|raise|establish|start|incorporat|since its)\w*\W+(?:\w+\W+){0,3}$", re.I)
META = re.compile(r"(?:published|updated|posted|last modified|date)\s*:?\s*$", re.I)


def strict_hits(text, sentence=False):
    """Calendar words in `text` that are not glued to the next word and not a Published/Updated label.
    sentence=True also accepts a bare year tied to the figure ("closed 2025", "in 2026"), unless it follows
    founded / launched / raised."""
    text = text or ""
    found = []
    for rx in ([STRICT, YEAR] if sentence else [STRICT]):
        for m in rx.finditer(text):
            after = text[m.end():m.end() + 1]
            before = text[max(0, m.start() - 1):m.start()]
            if after.isalpha() or before.isalpha() or re.match(r",?\s*20\d\d[A-Za-z]", text[m.end():]):
                continue  # glued to the next word: a listing card or metadata line
            if META.search(text[max(0, m.start() - 20):m.start()]):
                continue
            if NOT_FIGURE_DATE.search(text[max(0, m.start() - 40):m.start()]):
                continue  # the date of a founding, launch or funding round, not of the figure
            found.append(m.group(0).strip().rstrip(".,"))
    return found


def _norm(s):
    return re.sub(r"\s+", " ", p4.norm_sentence(s))


def strict_period(con, claim_ids):
    """claim_id -> (bool, words, where) using the claim's sentence and its block paragraph on every page it is on."""
    k = p4.load_claims(con)
    k["claim_id"] = [p4.claim_key(c, s) for c, s in zip(k.company_id, k.raw_text)]
    k = k[k.claim_id.isin(claim_ids)]
    paths = dict(con.execute("SELECT id, html_path FROM pages"))
    cache, out = {}, {}
    for cid, g in k.groupby("claim_id"):
        words, where = [], None
        for r in g.itertuples():
            w = strict_hits(r.raw_text, sentence=True)
            if w:
                words += w
                where = where or "claim sentence"
                continue
            if r.page_id not in cache:
                cache[r.page_id] = paragraphs(read_html(paths[r.page_id]))[0] if paths.get(r.page_id) else []
            key = _norm(r.raw_text)[:200]
            para = next((p for p in cache[r.page_id] if key in _norm(p)), None)
            if para is None:  # sentence built across a merged abbreviation: try its start
                para = next((p for p in cache[r.page_id] if key[:80] in _norm(p)), None)
            w = strict_hits(para or "")
            if w:
                words += w
                where = where or "same paragraph"
        out[cid] = (bool(words), "; ".join(dict.fromkeys(words)) or None, where)
    return out


# ---- stats v3 ----------------------------------------------------------------------------------------
def stats_v3():
    p5.reviewed_v2 = reviewed_v3  # final_v2/stats_v2 look reviewed_v2 up at call time
    try:
        st, u = p5.stats_v2()
    finally:
        p5.reviewed_v2 = _orig_reviewed_v2
    con = connect()
    acc = u[u.is_own_company_revenue == "yes"].copy()
    fig = acc[acc.claim_type == "figure"]
    sp = strict_period(con, set(fig.claim_id))
    u["period_strict"] = [sp.get(c, (False,))[0] if c in sp else False for c in u.claim_id]
    u["period_strict_words"] = [sp.get(c, (None, None))[1] for c in u.claim_id]
    u["period_strict_where"] = [sp.get(c, (None, None, None))[2] for c in u.claim_id]
    fig_cos = set(fig.company_id)
    strict_cos = set(u[(u.is_own_company_revenue == "yes") & (u.claim_type == "figure") & u.period_strict].company_id)
    lenient_cos = set(acc[acc.company_id.isin(fig_cos) & acc.period_calendar.astype(bool)].company_id)
    n = len(fig_cos)
    name = lambda ids: sorted(set(acc[acc.company_id.isin(ids)].company))
    d = st["disclosure_of_figure_companies"]
    d["period_calendar_phase5_rule"] = d.pop("period_calendar_date_or_as_of")
    d["period_calendar_phase5_rule"]["rule"] = (
        "reviewer said a period is given AND the reviewer's period evidence names a month, any 20xx year, a quarter, "
        "'fiscal' or 'as of'; that evidence could be a page date, listing date or byline")
    d["period_calendar_date_or_as_of"] = {
        "count": len(strict_cos), "pct_of_base": p5.pct(len(strict_cos), n),
        "rule": "strict: a calendar date, month, year tied to the figure, quarter/fiscal year or 'as of' inside a "
                "figure claim's own sentence or its HTML paragraph; page metadata, listing dates, bylines and "
                "headers do not count"}
    d["_names"]["period_strict"] = name(strict_cos)
    d["_names"]["period_only_by_phase5_rule"] = name(lenient_cos - strict_cos)
    d["_names"]["period_strict_not_phase5_rule"] = name(strict_cos - lenient_cos)
    d["period_any"]["note"] = "reviewer judgment over all accepted claims; can rest on a page date or relative window"
    st["phase6"] = {
        "gamma": {"decision": "counted as a figure (USD 100M ARR)",
                  "evidence": "separate <svg data-icon='dollar-sign' aria-hidden='true'> icon inside the "
                              "'Annual recurring revenue / 100M' card on gamma.app/about; no text '$', no CSS "
                              "pseudo-element, no image alt"},
        "period_rules": {"phase5": d["period_calendar_phase5_rule"]["count"], "strict": len(strict_cos)},
        "source_detection": "rule-based (word list in the extractor, then the reviewer's judgment); none found",
        "yc_share_of_sample_pct": st["by_source_list"].get("YC (AI-tagged)", {}).get("pct_of_sample"),
    }
    yc = next((v for k, v in st["by_source_list"].items() if k.lower().startswith("yc")), None)
    st["denominator"]["yc_crawled_ok"] = yc["crawled_ok"] if yc else None
    st["denominator"]["yc_pct_of_sample"] = p5.pct(yc["crawled_ok"], st["denominator"]["companies_crawled_ok"]) if yc else None
    st["phase6"]["yc_share_of_sample_pct"] = st["denominator"]["yc_pct_of_sample"]
    return st, u


def cmd_stats():
    st, u = stats_v3()
    (EXPORTS / "final_stats_v3.json").write_text(json.dumps(st, indent=2, default=str, ensure_ascii=False),
                                                 encoding="utf-8")
    flat = []

    def walk(prefix, v):
        if isinstance(v, dict):
            for k, x in v.items():
                walk(f"{prefix}.{k}" if prefix else k, x)
        elif isinstance(v, list):
            flat.append((prefix, "; ".join(map(str, v))))
        else:
            flat.append((prefix, v))
    walk("", st)
    pd.DataFrame(flat, columns=["metric", "value"]).to_csv(EXPORTS / "final_stats_v3.csv", index=False,
                                                           encoding="utf-8")
    cols = p5.REVIEW_OUT_COLS + ["definition_kind", "period_calendar", "period_strict", "period_strict_words",
                                 "period_strict_where", "date", "date_method", "first_seen_wayback", "wayback_note"]
    u[cols].to_csv(EXPORTS / "claims_reviewed_v3.csv", index=False, encoding="utf-8")
    f = u[(u.is_own_company_revenue == "yes") & (u.claim_type == "figure")]
    f[["company", "claim_id", "period_calendar", "period_evidence", "period_strict", "period_strict_words",
       "period_strict_where", "sentence", "page_url"]].sort_values(["company", "claim_id"]).to_csv(
        EXPORTS / "period_strict_v3.csv", index=False, encoding="utf-8")
    d = st["disclosure_of_figure_companies"]
    h = st["headline_figure_companies"]
    print(f"figure companies {h['count']} of {st['denominator']['companies_crawled_ok']} ({h['pct_of_denominator']}%)")
    print(f"period: phase5 rule {d['period_calendar_phase5_rule']['count']}, strict {d['period_calendar_date_or_as_of']['count']}")
    print("  only by phase5 rule:", d["_names"]["period_only_by_phase5_rule"])
    print("  strict but not phase5:", d["_names"]["period_strict_not_phase5_rule"])
    print("own", d["explain_own_calculation"]["count"], "anydef", d["include_any_definition_line"]["count"],
          "period_any", d["period_any"]["count"], "src", d["outside_source"]["count"],
          "none", d["none_of_definition_period_source"]["count"], d["_names"]["none_of_definition_period_source"])
    print("metric", st["metric_split_of_figure_companies (a company can use several)"],
          "rr/ann", st["metric_run_rate_or_annualized"])
    print("secondary", st["secondary_any_own_revenue_statement"]["count"], "upper",
          st["upper_bound_including_unsure"])
    print("yc", st["denominator"]["yc_crawled_ok"], st["denominator"]["yc_pct_of_sample"])


# ---- company check file ----------------------------------------------------------------------------------
def _money(v):
    return f"${v / 1e9:.1f}B" if v >= 1e9 else f"${v / 1e6:g}M" if v >= 1e6 else f"${v / 1e3:g}K"


# weak as a showcase sentence: text glued from two elements ("AgentFaster", "2025MarqVision"), a third-person bio,
# or an event blurb ("speaks at ... on Dec. 3")
WEAK = re.compile(r"[a-z]{3}[A-Z][a-z]|\d{4}[A-Z]|\b(?:he|she|his|her)\b|speaks at|keynote|webinar")
POSTY = re.compile(r"/(?:blog|news|press|post|posts|announcements?|newsroom|stories)/", re.I)


def cmd_check():
    con = connect()
    u = pd.read_csv(EXPORTS / "claims_reviewed_v3.csv")
    st = json.loads((EXPORTS / "final_stats_v3.json").read_text(encoding="utf-8"))
    ptype = dict(con.execute("SELECT url, page_type FROM pages"))
    f = u[(u.is_own_company_revenue == "yes") & (u.claim_type == "figure")].copy()
    f["page_type"] = f.page_url.map(ptype)
    # strongest own-revenue claim: dated post / press release first, then a date in the text, then a page date,
    # then the larger amount, then the more complete sentence
    # then the company's largest stated amount (its latest milestone), then a full sentence over a heading
    f["_amt"] = f.native_amount.fillna(0)
    f["_score"] = ((f.page_type == "post") | f.page_url.str.contains(POSTY)).astype(int) * 10000 \
        + f.period_strict.astype(bool).astype(int) * 4000 + (f.date_method == "page date").astype(int) * 2000 \
        + f.groupby("company")._amt.rank(pct=True) * 1000 + f.sentence.str.len().clip(upper=200) / 2 \
        + f.sentence.str.contains(r"\bas of\b|announc|\bwe (?:have|just|hit|crossed|passed|surpassed|reached)\b",
                                  case=False, regex=True).astype(int) * 600 \
        - pd.Series([bool(WEAK.search(s.replace(c, ""))) for s, c in zip(f.sentence, f.company)],
                    index=f.index).astype(int) * 20000
    new = set(st["unclear_claims_pass"]["new_companies_in_headline"])
    rows = []
    for co, g in f.sort_values("_score", ascending=False).groupby("company", sort=True):
        r = g.iloc[0]
        s = r.sentence if len(r.sentence) < 300 else r.sentence[:292].rsplit(" ", 1)[0] + " ..."
        if r.period_strict:
            per = f"text: {r.period_strict_words} ({r.period_strict_where})"
        elif isinstance(r.date_method, str):
            per = f"{r.date_method}: {r.date} (not in the claim text)"
        else:
            per = "none found"
        amt = (_money(r.revenue_usd) if pd.notna(r.revenue_usd) else
               f"{r.currency} {r.native_amount:,.0f}" if pd.notna(r.native_amount) else None)
        rows.append({"company": co, "domain": r.domain, "best_claim_sentence": s, "page_url": r.page_url,
                     "metric_type": r.metric_type, "amount_text": amt, "currency": r.currency,
                     "period_from": per,
                     "counts_for_date_in_text": "yes: " + "; ".join(
                         dict.fromkeys(g[g.period_strict.astype(bool)].period_strict_words.dropna())) if
                     g.period_strict.astype(bool).any() else "no",
                     "added_in_unclear_pass": ("yes (counted as a figure only from Phase 6: dollar-sign icon)"
                                               if r.claim_id == GAMMA_ID else "yes") if co in new else "no",
                     "human_check": ""})
    out = pd.DataFrame(rows)
    path = EXPORTS / f"company_check_{len(out)}.csv"
    out.to_csv(path, index=False, encoding="utf-8")
    print(f"{path}: {len(out)} rows; flagged {out[out.added_in_unclear_pass != 'no'].company.tolist()}")
    print(out[["company", "amount_text", "metric_type", "period_from"]].to_string())


# ---- charts / package from v3 ----------------------------------------------------------------------------
def cmd_archive():
    ARCHIVE.mkdir(parents=True, exist_ok=True)
    (ARCHIVE / "charts").mkdir(exist_ok=True)
    for n in ["headline_numbers.md", "drafts.md", "method_note.md", "claims_public.csv"]:
        if (FINAL / n).exists() and not (ARCHIVE / n).exists():
            shutil.copy2(FINAL / n, ARCHIVE / n)
    for p in (FINAL / "charts").glob("*.png"):
        if not (ARCHIVE / "charts" / p.name).exists():
            shutil.copy2(p, ARCHIVE / "charts" / p.name)
    print(f"archived to {ARCHIVE}: {sorted(x.name for x in ARCHIVE.rglob('*') if x.is_file())}")


def cmd_charts():
    p5.cmd_charts(stats="final_stats_v3.json", claims="claims_reviewed_v3.csv")


def cmd_package():
    p5.cmd_package(claims="claims_reviewed_v3.csv",
                   data_files=["final_stats_v3.json", "final_stats_v3.csv", "claims_reviewed_v3.csv",
                               "period_strict_v3.csv", "unclear_reviewed.csv", "spot_check_20.csv", "companies.csv"]
                   + [p.name for p in EXPORTS.glob("company_check_*.csv")])


def main():
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    fn = globals().get(f"cmd_{cmd}")
    if not fn:
        sys.exit(f"unknown command {cmd}")
    fn()


if __name__ == "__main__":
    main()
