"""Phase 8: final QA and packaging. Earlier exports are not touched; a changed number goes to v5 files.

    python -m src.run_phase8 reverify   # report/final/claims_reverified.csv, source_urls_v4.csv (stops on a failed row)
    python -m src.run_phase8 stats      # data/exports/*_v5 (same-claim date rule)
    python -m src.run_phase8 verify     # report/final/numbers_verification.md
    python -m src.run_phase8 companies  # data/exports/companies_v5.csv (final list with status)
    python -m src.run_phase8 charts | package | bundle

Same-claim date rule (Phase 8): a company counts for "date with a year" only if the date sits in the sentence or
paragraph of the quoted claim, or of another claim merged into the same figure (same group_id: same company,
metric, currency and amount). A date on a different figure of the same company does not carry over.
"""
import json
import re
import sqlite3
import sys
import zipfile

import pandas as pd

from . import run_phase4 as p4
from . import run_phase5 as p5
from . import run_phase6 as p6
from . import run_phase7 as p7
from .db import read_html
from .extract import paragraphs

EXPORTS, FINAL = p5.EXPORTS, p5.FINAL
DB = EXPORTS.parent / "arr_audit.db"
CHECK_V4 = EXPORTS / "company_check_28_v4.csv"
WS = lambda s: re.sub(r"\s+", " ", s or "").strip()
MONEY = re.compile(r"(?:(US\$|\$|€|£|EUR|USD|KRW)\s?(\d[\d,]*(?:\.\d+)?)|(\d[\d,]*(?:\.\d+)?)\s?(EUR|USD|KRW))"
                   r"\s*(k|m|b|bn|thousand|million|billion)?\b", re.I)
MULT = {"k": 1e3, "thousand": 1e3, "m": 1e6, "million": 1e6, "b": 1e9, "bn": 1e9, "billion": 1e9}
METRIC = {"ARR": re.compile(r"\bARR\b|annual recurring revenue", re.I),
          "run_rate": re.compile(r"run[- ]rate", re.I),
          "annualized_revenue": re.compile(r"annuali[sz]ed\s+(?:revenue|run)", re.I)}
CUR = {"$": "USD", "us$": "USD", "usd": "USD", "€": "EUR", "eur": "EUR", "£": "GBP", "krw": "KRW"}


def amounts(text):
    out = []
    for m in MONEY.finditer(text or ""):
        sym, num = (m.group(1), m.group(2)) if m.group(1) else (m.group(4), m.group(3))
        v = float(num.replace(",", "")) * MULT.get((m.group(5) or "").lower(), 1)
        out.append((CUR[sym.lower()], v))
    return out


def _strict_ids(con, ids):
    old = p6.STRICT
    p6.STRICT = p7.STRICT_V4
    try:
        return p6.strict_period(con, ids)
    finally:
        p6.STRICT = old


def quoted_claims(u, c):
    """company -> the reviewed claim row behind best_claim_sentence (figure claim on that page)."""
    f = u[(u.is_own_company_revenue == "yes") & (u.claim_type == "figure")]
    out = {}
    for r in c.itertuples():
        g = f[(f.company == r.company) & (f.sentence.map(WS) == WS(r.best_claim_sentence))]
        on_page = g[(g.page_url == r.page_url) | g.page_urls.fillna("").str.contains(re.escape(r.page_url))]
        out[r.company] = (on_page if len(on_page) else g).iloc[0] if len(g) else None
    return out


def same_claim_dates(con, u, q):
    """company -> (bool, words) using only claims in the quoted claim's group."""
    out = {}
    for co, row in q.items():
        ids = u[u.group_id == row.group_id].claim_id.tolist()
        res = _strict_ids(con, ids)
        words = [w for ok, ws, _ in res.values() if ok for w in ws.split("; ")]
        out[co] = (bool(words), "; ".join(dict.fromkeys(words)))
    return out


def cmd_reverify():
    con = sqlite3.connect(DB)
    c = pd.read_csv(CHECK_V4, dtype=str).fillna("")
    u = pd.read_csv(EXPORTS / "claims_reviewed_v4.csv")
    q = quoted_claims(u, c)
    dates = same_claim_dates(con, u, q)
    rows, urls, fails = [], [], []
    for r in c.itertuples():
        page = con.execute("SELECT p.html_path, p.status_code FROM pages p JOIN companies k ON k.id = p.company_id "
                           "WHERE p.url = ? AND k.name = ?", (r.page_url, r.company)).fetchone()
        notes = []
        html = read_html(page[0]) if page and page[0] else ""
        paras = paragraphs(html)[0] if html else []
        sent = WS(r.best_claim_sentence)
        para = next((p for p in paras if sent in p), "")
        found = bool(para) or sent in WS(re.sub(r"<[^>]+>", " ", html))
        cl = q[r.company]
        # figure: the amount in the sentence (or, for a heading, its card) equals the reviewed amount
        scope = sent if r.company != "Gamma" else ""
        got = amounts(scope)
        want = (cl.currency, float(cl.native_amount)) if cl is not None else None
        fig_ok = want in [(cu, v) for cu, v in got] if want else False
        if r.company == "Gamma":
            i = html.find("Annual recurring revenue")
            card = html[html.rfind("<svg", 0, i):i + 200]  # the card: its icon, label and number
            icon = re.match(r"<svg[^>]*data-icon=\"dollar-sign\"", card)
            num = re.search(r"Annual recurring revenue</p><p[^>]*>100M<", card)
            fig_ok = bool(icon and num)
            notes.append("raw HTML: <svg data-icon=\"dollar-sign\"> icon beside '100M' in the 'Annual recurring revenue'"
                         " card; no text '$'" if fig_ok else "dollar-sign icon or 100M NOT found in the card")
        if r.company == "MarqVision":
            notes.append("page states '$22 million (about KRW 30 billion)': USD is the company's own figure, KRW its "
                         "own approximation; labelled USD $22M (company-stated), not converted by us; MarqVision's "
                         "other posts give KRW only (KRW 30 billion, KRW 13 billion)")
        if r.company == "Zeit AI":
            notes.append("EUR figure (€1M), counted as a figure, not converted")
        met_ok = bool(METRIC[r.metric_type].search(sent)) if r.metric_type in METRIC else False
        if r.company == "Gamma":
            met_ok = "Annual recurring revenue" in sent
        old_yes = r.counts_for_date_in_text.startswith("yes")
        new_yes, words = dates[r.company] if cl is not None else (False, "")
        date_in_claim = "yes" if new_yes else "no"
        if old_yes == new_yes:
            date_ok = "yes"
            if new_yes:
                notes.append(f"date in the same claim: {words}")
        elif r.company == "Cognition" and not new_yes:
            date_ok = "yes"
            notes.append("changed: date_in_claim yes -> no. 'September 2024; June 2025' belongs to a different claim "
                         "(Devin ARR $1M -> $73M, funding-growth post), not to the $1.4B run-rate claim; the $1.4B "
                         "sentence says only 'September' with no year")
        else:
            date_ok = "no"
            notes.append(f"date verdict changed: v4 '{r.counts_for_date_in_text}' vs same-claim '{words or 'no'}'")
        if r.company == "Retell AI" and new_yes:
            notes.append("the dated sentence ('As of November 2026 ... $100M annualized revenue run rate', homepage) "
                         "is merged into the same $100M run-rate figure as the quoted sentence")
        if r.company == "Higgsfield":
            notes.append("'October 23, 2026' in the paragraph is the $1B date; the claim counts via 'early November 2026'")
        if not found:
            notes.append("sentence NOT found in stored HTML")
        if "�" in sent:
            notes.append("stored HTML has a replacement character where the page has a dash; matched as stored")
        row = {"company": r.company, "claim_found_exactly": "yes" if found else "no",
               "figure_ok": "yes" if fig_ok else "no", "metric_ok": "yes" if met_ok else "no", "date_ok": date_ok,
               "date_in_claim": date_in_claim, "notes": " | ".join(notes)}
        rows.append(row)
        if "no" in (row["claim_found_exactly"], row["figure_ok"], row["metric_ok"], row["date_ok"]):
            fails.append(row)
        urls.append({"company": r.company, "url": r.page_url,
                     "matched": "yes" if (page and page[1] == 200 and found) else "no"})
    out = pd.DataFrame(rows)
    out.to_csv(FINAL / "claims_reverified.csv", index=False, encoding="utf-8")
    pd.DataFrame(urls).to_csv(FINAL / "source_urls_v4.csv", index=False, encoding="utf-8")
    pd.set_option("display.width", 250)
    print(out[["company", "claim_found_exactly", "figure_ok", "metric_ok", "date_ok", "date_in_claim"]].to_string())
    print("urls matched:", sum(x["matched"] == "yes" for x in urls), "of", len(urls))
    if fails:
        for f in fails:
            print("FAIL:", f)
        sys.exit(f"{len(fails)} row(s) failed: stopping")


def stats_v5():
    st, u, c = p7.stats_v4()
    con = sqlite3.connect(DB)
    cc = pd.read_csv(CHECK_V4, dtype=str).fillna("")
    q = quoted_claims(u.assign(page_urls=u.get("page_urls")), cc)
    dates = same_claim_dates(con, u, q)
    cos = {co for co, (ok, _) in dates.items() if ok}
    d = st["disclosure_of_figure_companies"]
    n = d["base_companies"]
    v4 = json.loads((EXPORTS / "final_stats_v4.json").read_text(encoding="utf-8"))
    d["period_calendar_date_or_as_of"] = {
        "count": len(cos), "pct_of_base": p5.pct(len(cos), n),
        "rule": d["period_calendar_date_or_as_of"]["rule"] + "; the date must belong to the quoted figure claim "
                "(same group: company, metric, currency, amount), not to another figure of the same company"}
    d["_names"]["period_strict"] = sorted(cos)
    tl = st["phase7"]["period_with_timeline_headings"]["added_companies"]
    st["phase7"]["period_with_timeline_headings"].update(count=len(cos) + len(tl), pct_of_base=p5.pct(len(cos) + len(tl), n))
    st["phase6"]["period_rules"]["strict"] = len(cos)
    st["phase8"] = {
        "period_strict_v4": v4["disclosure_of_figure_companies"]["period_calendar_date_or_as_of"]["count"],
        "period_strict_v5": len(cos),
        "dropped_v4_to_v5": sorted(set(v4["disclosure_of_figure_companies"]["_names"]["period_strict"]) - cos),
        "same_claim_rule": "a date counts only for the figure it is stated with (same group_id)",
        "marqvision": "page states '$22 million (about KRW 30 billion)'; labelled USD $22M as stated by the company, "
                      "not converted by us; listed with the non-USD cases because its other posts give KRW only",
    }
    return st, u, cc, dates


def cmd_stats():
    st, u, cc, dates = stats_v5()
    (EXPORTS / "final_stats_v5.json").write_text(json.dumps(st, indent=2, default=str, ensure_ascii=False),
                                                 encoding="utf-8")
    flat = []

    def walk(prefix, v):
        if isinstance(v, dict):
            for k, x in v.items():
                walk(f"{prefix}.{k}" if prefix else k, x)
        else:
            flat.append((prefix, "; ".join(map(str, v)) if isinstance(v, list) else v))
    walk("", st)
    pd.DataFrame(flat, columns=["metric", "value"]).to_csv(EXPORTS / "final_stats_v5.csv", index=False, encoding="utf-8")
    cols = pd.read_csv(EXPORTS / "claims_reviewed_v4.csv", nrows=0).columns.tolist()
    u[cols].to_csv(EXPORTS / "claims_reviewed_v5.csv", index=False, encoding="utf-8")
    cc["counts_for_date_in_text"] = [("yes: " + dates[co][1]) if dates[co][0] else "no" for co in cc.company]
    cc.to_csv(EXPORTS / "company_check_28_v5.csv", index=False, encoding="utf-8")
    print(json.dumps(st["phase8"], indent=1, ensure_ascii=False))


def cmd_verify():
    con = sqlite3.connect(DB)
    st = json.loads((EXPORTS / "final_stats_v5.json").read_text(encoding="utf-8"))
    u = pd.read_csv(EXPORTS / "claims_reviewed_v5.csv")
    acc = u[u.is_own_company_revenue == "yes"]
    fig = acc[acc.claim_type == "figure"]
    F = set(fig.company)
    n = len(F)
    status = dict(con.execute("SELECT list_status, COUNT(*) FROM companies WHERE in_final_list = 1 GROUP BY 1"))
    total = sum(status.values())
    den = status.get("ok", 0)
    yc = con.execute("SELECT COUNT(*) FROM companies WHERE in_final_list = 1 AND list_status = 'ok' "
                     "AND (';' || source || ';') LIKE '%;yc;%'").fetchone()[0]
    a = acc[acc.company.isin(F)]
    by = lambda m: set(a[m].company)
    per, anydef, src = by(a.gives_period == "yes"), by(a.gives_definition == "yes"), by(a.gives_source == "yes")
    own = by(a.definition_kind == "own_method")
    none = F - anydef - per - src
    cc = pd.read_csv(EXPORTS / "company_check_28_v5.csv", dtype=str).fillna("")
    dated = int(cc.counts_for_date_in_text.str.startswith("yes").sum())
    met = {k: len(set(fig[fig.metric_type == k].company)) for k in ["ARR", "run_rate", "annualized_revenue", "revenue"]}
    rr = len(set(fig[fig.metric_type.isin(["run_rate", "annualized_revenue"])].company))
    spot = pd.read_csv(EXPORTS / "spot_check_20.csv", dtype=str).fillna("")
    agree = int((spot.human_verdict.str.lower().str.startswith("agree") | (spot.human_verdict.str.lower() == "yes")).sum())
    hc = cc.human_check.str.strip().str.lower().str.startswith("yes").sum()
    P = lambda k, d: f"{k} of {d} ({p5.pct(k, d)}%)"
    d = st["disclosure_of_figure_companies"]
    rows = [
        ("Final list", f"{total}", "961", total == 961, ""),
        ("Denominator (ok) = 961 - dead - excluded", f"{den} = {total} - {status.get('dead')} - {status.get('excluded')}",
         "939 (961 - 11 - 11)", den == 939 and status.get("dead") == 11 and status.get("excluded") == 11, ""),
        ("Currency figure for own revenue", P(n, den), "28 of 939 (3.0%)", (n, den) == (28, 939)
         and st["headline_figure_companies"]["count"] == n, ""),
        ("Date with a year in the claim sentence or paragraph", P(dated, n), "11 of 28", dated == 11
         and d["period_calendar_date_or_as_of"]["count"] == dated,
         "Cognition's dates belong to a different claim ($73M Devin ARR), not the quoted $1.4B; same-claim rule gives 10"),
        ("Any period", P(len(per), n), "24 of 28", len(per) == 24 and d["period_any"]["count"] == len(per), ""),
        ("Explains its own calculation", P(len(own), n), "1 of 28", len(own) == 1, ", ".join(sorted(own))),
        ("Any definition line", P(len(anydef), n), "2 of 28", len(anydef) == 2, ", ".join(sorted(anydef))),
        ("Cite an outside source", P(len(src), n), "0 of 28", len(src) == 0 and d["outside_source"]["count"] == 0, ""),
        ("No period, no definition, no source", P(len(none), n), "4 of 28", len(none) == 4, ", ".join(sorted(none))),
        ("ARR", str(met["ARR"]), "21", met["ARR"] == 21, ""),
        ("Run rate", str(met["run_rate"]), "7", met["run_rate"] == 7, ""),
        ("Annualized", str(met["annualized_revenue"]), "5", met["annualized_revenue"] == 5, ""),
        ("Plain revenue", str(met["revenue"]), "0", met["revenue"] == 0, ""),
        ("Run rate or annualized", P(rr, n), "10 of 28", rr == 10 and st["metric_run_rate_or_annualized"] == rr, ""),
        ("Any own-revenue statement incl. growth-only", P(len(set(acc.company)), den), "34 of 939",
         len(set(acc.company)) == 34 and st["secondary_any_own_revenue_statement"]["count"] == 34, ""),
        ("Human spot check", f"{agree} of {len(spot)}", "18 of 20", (agree, len(spot)) == (18, 20), ""),
        ("Company check", f"{hc} of {len(cc)}", "28 of 28", (hc, len(cc)) == (28, 28), ""),
        ("YC share of sample", P(yc, den), "787 of 939", yc == 787 and st["denominator"]["yc_crawled_ok"] == yc, ""),
        ("Timeline secondary (not in the expected list)",
         P(st["phase7"]["period_with_timeline_headings"]["count"], n), "-", None, "follows the date count + AiSDR, Langdock"),
    ]
    lines = ["# Numbers verification (Phase 8)", "",
             "Recomputed from `data/arr_audit.db` (companies, pages) and the reviewed claims "
             "(`data/exports/claims_reviewed_v5.csv`, same rows as v4), and checked against `final_stats_v5.json` "
             "(v4 plus the same-claim date rule).", "",
             "| Number | My value | Expected | Result | Note |", "|---|---|---|---|---|"]
    for name, mine, exp, ok, note in rows:
        lines.append(f"| {name} | {mine} | {exp} | {'-' if ok is None else 'PASS' if ok else 'FAIL'} | {note} |")
    passed = sum(1 for r in rows if r[3] is True)
    failed = sum(1 for r in rows if r[3] is False)
    lines += ["", f"PASS {passed}, FAIL {failed}."]
    (FINAL / "numbers_verification.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


def cmd_charts():
    p5.cmd_charts(stats="final_stats_v5.json", claims="claims_reviewed_v5.csv")


def cmd_package():
    p5.cmd_package(claims="claims_reviewed_v5.csv",
                   data_files=["final_stats_v4.json", "final_stats_v4.csv", "claims_reviewed_v4.csv",
                               "period_strict_v4.csv", "company_check_28.csv", "company_check_28_v4.csv",
                               "final_stats_v5.json", "final_stats_v5.csv", "claims_reviewed_v5.csv",
                               "company_check_28_v5.csv", "unclear_reviewed.csv", "spot_check_20.csv", "companies.csv"])
    pub = pd.read_csv(FINAL / "claims_public.csv")
    gamma = (pub.company == "Gamma") & (pub.claim_type == "figure")
    pub.insert(pub.columns.get_loc("currency") + 1, "currency_source",
               ["icon" if g else ("text" if isinstance(c, str) else None) for g, c in zip(gamma, pub.currency)])
    pub.to_csv(FINAL / "claims_public.csv", index=False, encoding="utf-8")
    print(f"claims_public rows {len(pub)}; currency_source {pub.currency_source.value_counts(dropna=False).to_dict()}")


def cmd_companies():
    """data/exports/companies_v5.csv: the final list of 961 with its final status (ok / dead / excluded)."""
    con = sqlite3.connect(DB)
    c = pd.read_sql("SELECT name, domain, source AS sources, list_status AS status, dead_reason FROM companies "
                    "WHERE in_final_list = 1 ORDER BY name COLLATE NOCASE", con)
    c.to_csv(EXPORTS / "companies_v5.csv", index=False, encoding="utf-8")
    print(len(c), c.status.value_counts().to_dict())


def cmd_bundle():
    files = [(FINAL / "claims_public.csv", "claims_public.csv"),
             (EXPORTS / "company_check_28_v4.csv", "company_check_28_v4.csv"),
             (EXPORTS / "company_check_28_v5.csv", "company_check_28_v5.csv"),
             (EXPORTS / "final_stats_v4.json", "final_stats_v4.json"),
             (EXPORTS / "final_stats_v5.json", "final_stats_v5.json")]
    files += [(p, f"charts/{p.name}") for p in sorted((FINAL / "charts").glob("*.png"))]
    files += [(FINAL / n, n) for n in ["headline_numbers.md", "method_note.md", "numbers_verification.md",
                                       "claims_reverified.csv", "source_urls_v4.csv", "README.md"]]
    out = FINAL / "arr_audit_bundle.zip"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for p, arc in files:
            z.write(p, arc)
    with zipfile.ZipFile(out) as z:
        for i in z.infolist():
            print(f"{i.file_size:>9}  {i.filename}")


def main():
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    fn = globals().get(f"cmd_{sys.argv[1] if len(sys.argv) > 1 else ''}")
    if not fn:
        sys.exit("unknown command")
    fn()


if __name__ == "__main__":
    main()
