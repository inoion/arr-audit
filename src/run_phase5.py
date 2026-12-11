"""Phase 5: spot check, unclear-claims pass, claim_type, merged duplicates, final stats v2, charts, final package.

    python -m src.phase5_judgments      # data/review_judgments_phase5.json (the hand-written review)
    python -m src.run_phase5 spot       # read spot_check_20.csv (human_verdict), report agree / disagree
    python -m src.run_phase5 unclear    # data/exports/unclear_reviewed.csv
    python -m src.run_phase5 wayback    # Wayback first-seen for newly accepted undated claims (ScrapeOps wrapper)
    python -m src.run_phase5 stats      # data/exports/final_stats_v2.json / .csv, claims_reviewed_v2.csv
    python -m src.run_phase5 charts     # report/final/charts/*.png
    python -m src.run_phase5 package    # report/final/claims_public.csv, report/final/data/*
    python -m src.build_texts           # report/final/*.md from final_stats_v2.json (Step 5)

Nothing here changes spot_check_20.csv, self_claims_reviewed.csv, review_judgments.json or the Phase 3 exports.
"""
import argparse
import json
import re
import shutil
import sys

import pandas as pd

from . import run_phase4 as p4
from .config import DATA
from .db import connect, now

EXPORTS = DATA / "exports"
J5 = DATA / "review_judgments_phase5.json"
SPOT = EXPORTS / "spot_check_20.csv"
FINAL = DATA.parent / "report" / "final"
OWN_METHOD = re.compile(r"four weeks|multipl", re.I)  # Higgsfield-style own method; MarqVision's line is generic


# ---- Step 1: spot check -------------------------------------------------------------------
def read_spot():
    """human_verdict: a value starting with 'agree' is agree (text in brackets is a note);
    'disagree: <reason>' is a disagree. Stops if any row is empty."""
    s = pd.read_csv(SPOT, dtype=str).fillna("")
    empty = s[s.human_verdict.str.strip() == ""]
    if len(empty):
        sys.exit(f"human_verdict empty in {len(empty)} rows; stopping")
    hv = s.human_verdict.str.strip()
    s["human"] = ["agree" if v.lower().startswith("agree") else
                  "disagree" if v.lower().startswith("disagree") else "unreadable" for v in hv]
    s["reason"] = [v.split(":", 1)[1].strip() if h == "disagree" and ":" in v else "" for v, h in zip(hv, s.human)]
    if (s.human == "unreadable").any():
        sys.exit(f"unreadable human_verdict: {s[s.human == 'unreadable'].human_verdict.tolist()}")
    return s


def spot_overrides():
    """Apply the human verdict: follow the reason; default (no usable reason) = not an own-revenue claim."""
    out = {}
    for r in read_spot().itertuples():
        if r.human != "disagree":
            continue
        if re.search(r"growth", r.reason, re.I):
            out[r.claim_id] = {"claim_type": "growth_only", "spot": f"disagree: {r.reason}"}
        else:
            out[r.claim_id] = {"is_own_company_revenue": "no", "rejection_reason": f"human spot check: {r.reason}",
                               "spot": f"disagree: {r.reason}"}
    return out


def cmd_spot():
    s = read_spot()
    print(f"spot check: {len(s)} rows, agree {int((s.human == 'agree').sum())}, "
          f"disagree {int((s.human == 'disagree').sum())}")
    for r in s[s.human == "disagree"].itertuples():
        print(f"  {r.claim_id} {r.company}: {r.sentence[:90]!r} -> {r.reason}")


# ---- review table v2 -------------------------------------------------------------------------
AMT = re.compile(r"(KRW|€|EUR|\$|R\$|£)\s?([\d.,]+)\s*(billion|million|bn|[MBK])?", re.I)
MULT = {"billion": 1e9, "bn": 1e9, "b": 1e9, "million": 1e6, "m": 1e6, "k": 1e3}


def native_amount(sentence):
    m = AMT.search(sentence or "")
    if not m:
        return None
    try:
        v = float(m.group(2).replace(",", ""))
    except ValueError:
        return None
    return v * MULT.get((m.group(3) or "").lower(), 1)


SAME_AS = {"f040821548ef": "a931c93aece4", "343bedf0f25c": "9094a6c29d37"}  # same growth statement, other page


def reviewed_v2(con=None):
    """Self, quoted_press and unclear unique claims with every judgment applied:
    Phase 4 judgments, Phase 5 unclear-claims judgments, carry-over after the splitter fix, claim_type, currency,
    and the human spot-check verdicts. Adds group_id (duplicates merged: same company, metric and amount)."""
    con = con or connect()
    u = p4.unique_claims(con)
    u = u[u.subject.isin(["self", "quoted_press", "unclear"])].copy()
    j4 = json.loads(p4.JUDGMENTS.read_text(encoding="utf-8"))
    j5 = json.loads(J5.read_text(encoding="utf-8"))
    j = {**j4, **j5["unclear"]}
    # carry-over: a Phase 4 sentence that the fixed splitter now joins to its start (same company)
    old = {r["claim_id"]: r for r in json.loads(p4.REVIEW_INPUT.read_text(encoding="utf-8"))}
    carried = {}
    for r in u.itertuples():
        if r.claim_id in j:
            continue
        hits = [k for k, o in old.items() if o["company"] == r.company and k in j4
                and p4.norm_sentence(o["sentence"]) in p4.norm_sentence(r.sentence)]
        if len(hits) == 1:
            j[r.claim_id] = dict(j4[hits[0]], note=(j4[hits[0]].get("note") or "") +
                                 f" [carried over from {hits[0]} after the Phase 5 sentence-split fix]")
            carried[r.claim_id] = hits[0]
    spot = spot_overrides()
    keys = ["is_own_company_revenue", "metric_type", "is_current_or_past_actual", "gives_definition", "gives_period",
            "gives_source", "revenue_usd", "rejection_reason", "note", "definition_evidence", "period_evidence",
            "source_evidence"]
    for k in keys:
        u[k] = [(j.get(c) or {}).get(k) for c in u.claim_id]
    u["is_own_company_revenue"] = u.is_own_company_revenue.fillna("not_reviewed")
    u["review_pass"] = ["phase5_unclear" if c in j5["unclear"] else "phase5_carry_over" if c in carried else
                        "phase4" if c in j4 else None for c in u.claim_id]
    u["phase4_verdict"] = [(j4.get(carried.get(c, c)) or {}).get("is_own_company_revenue") for c in u.claim_id]
    u["currency"] = [(j5["unclear"].get(c) or {}).get("currency") or j5["currency"].get(c) or
                     ("USD" if pd.notna(v) else None) for c, v in zip(u.claim_id, u.revenue_usd)]
    ct = []
    for c, own, v, cur in zip(u.claim_id, u.is_own_company_revenue, u.revenue_usd, u.currency):
        t = (j5["unclear"].get(c) or {}).get("claim_type") or (j5["claim_type"].get(c) or {}).get("claim_type")
        if own in ("yes", "unsure") and not t:
            t = "figure" if (pd.notna(v) or cur) else None
        ct.append(t)
    u["claim_type"] = ct
    u["spot_check"] = [None] * len(u)
    for c, o in spot.items():
        m = u.claim_id == c
        for k, v in o.items():
            u.loc[m, "spot_check" if k == "spot" else k] = v
    acc = u[u.is_own_company_revenue.isin(["yes", "unsure"])]
    bad = acc[acc.claim_type.isna()]
    if len(bad):
        sys.exit(f"accepted claims without claim_type: {bad.claim_id.tolist()}")
    badfig = acc[(acc.claim_type == "figure") & acc.revenue_usd.isna() & acc.currency.isin([None, "USD"])]
    if len(badfig):
        sys.exit(f"figure claims without an amount: {badfig.claim_id.tolist()}")
    # merge duplicates: same company + metric + amount (breadcrumb, listing, title, post) = one claim
    u["native_amount"] = [v if pd.notna(v) else (native_amount(s) if cur and cur != "USD" else None)
                          for v, s, cur in zip(u.revenue_usd, u.sentence, u.currency)]
    gid = []
    for r in u.itertuples():
        if r.is_own_company_revenue not in ("yes", "unsure"):
            gid.append(r.claim_id)
        elif pd.notna(r.native_amount):
            gid.append(f"{r.company_id}|{r.metric_type}|{r.currency}|{r.native_amount:.0f}")
        else:
            gid.append(SAME_AS.get(r.claim_id, r.claim_id))
    u["group_id"] = gid
    u["dup_of_group_rows"] = u.groupby("group_id").claim_id.transform("count")
    return u


def final_v2(con=None):
    """reviewed_v2 + Wayback first-seen + calendar flag + date/date_method (as Phase 4) + definition kind."""
    u = p4.wayback_dates(reviewed_v2(con))
    u["period_calendar"] = [(g == "yes") and bool(p4.CALENDAR.search(w if isinstance(w, str) else "")) for g, w in
                            zip(u.gives_period, u.period_evidence)]
    u["date"] = u.published_date.where(u.published_date.notna(), u.first_seen_wayback)
    u["date_method"] = ["page date" if isinstance(p, str) else ("Wayback first-seen" if isinstance(w, str) else None)
                        for p, w in zip(u.published_date, u.first_seen_wayback)]
    u["definition_kind"] = [None if g != "yes" else ("own_method" if OWN_METHOD.search(e if isinstance(e, str) else "") else "generic")
                            for g, e in zip(u.gives_definition, u.definition_evidence)]
    return u


REVIEW_OUT_COLS = ["claim_id", "group_id", "company", "domain", "subject", "sentence", "page_url", "review_pass",
                   "phase4_verdict", "is_own_company_revenue", "claim_type", "metric_type", "is_current_or_past_actual",
                   "revenue_usd", "currency", "native_amount", "gives_definition", "definition_evidence",
                   "gives_period", "period_evidence", "gives_source", "source_evidence", "rejection_reason", "note",
                   "spot_check", "n_pages", "page_urls"]


def cmd_unclear():
    u = reviewed_v2()
    x = u[u.review_pass == "phase5_unclear"]
    x[REVIEW_OUT_COLS].to_csv(EXPORTS / "unclear_reviewed.csv", index=False, encoding="utf-8")
    c = x.is_own_company_revenue.value_counts().to_dict()
    before = set(u[(u.review_pass != "phase5_unclear") & (u.is_own_company_revenue == "yes")].company)
    new = x[(x.is_own_company_revenue == "yes") & ~x.company.isin(before)]
    print(f"unclear reviewed {len(x)}: {c}")
    print("rejection reasons:", x[x.is_own_company_revenue == "no"].rejection_reason.str.split(r" \(").str[0]
          .value_counts().to_dict())
    for r in new.itertuples():
        print(f"  NEW {r.company} [{r.claim_type}] {r.sentence}")


# ---- Wayback for newly accepted undated claims ------------------------------------------------
def cmd_wayback():
    """Same method and caps as Phase 4 (<= 8 snapshots per page), only for pages not already in the cache."""
    from concurrent.futures import ThreadPoolExecutor
    from .config import get_api_key
    get_api_key()
    u = reviewed_v2()
    v = u[(u.is_own_company_revenue == "yes") & u.published_date.isna()].copy()
    v["needle"] = [p4.needle(s, a) for s, a in zip(v.sentence, v.amount_text)]
    cache = json.loads(p4.WAYBACK_FILE.read_text()) if p4.WAYBACK_FILE.exists() else {}
    todo = []
    for url, g in v.groupby("page_url"):
        res = (cache.get(url) or {}).get("result") or {}
        if any(n not in res for n in g.needle):
            todo.append(url)
    print(f"undated accepted claims {len(v)}; pages needing a Wayback lookup {len(todo)}")

    def work(url):
        c = cache.setdefault(url, {"snapshots": {}})
        needles = list(dict.fromkeys(v[v.page_url == url].needle))
        try:
            res = p4._first_seen(url, needles, c)
        except Exception as e:
            res = {n: (None, f"error {type(e).__name__}") for n in needles}
        c["result"] = {**(c.get("result") or {}), **res}
        return url, res
    with ThreadPoolExecutor(max_workers=20) as ex:
        for url, res in ex.map(work, todo):
            for n, (d, note) in res.items():
                print(f"  {d or '-':10} {note[:55]:55} {url[:70]}")
    p4.WAYBACK_FILE.write_text(json.dumps(cache, indent=1))


# ---- Step 4: final numbers ----------------------------------------------------------------------
def pct(n, d):
    return round(100 * n / d, 1) if d else None


def disclosure(acc, cos):
    """Company counts over the companies `cos`, using all of each company's accepted claims."""
    a = acc[acc.company_id.isin(cos)]
    by = lambda m: set(a[m].company_id)
    own = by(a.definition_kind == "own_method")
    anydef = by(a.gives_definition == "yes")
    per, cal, src = by(a.gives_period == "yes"), by(a.period_calendar), by(a.gives_source == "yes")
    n = len(cos)
    none = set(cos) - anydef - per - src
    f = lambda s: {"count": len(s), "pct_of_base": pct(len(s), n)}
    return {"base_companies": n,
            "explain_own_calculation": f(own), "include_any_definition_line": f(anydef),
            "period_calendar_date_or_as_of": f(cal), "period_any": f(per),
            "outside_source": f(src), "none_of_definition_period_source": f(none),
            "_names": {"explain_own_calculation": sorted(set(a[a.company_id.isin(own)].company)),
                       "include_any_definition_line": sorted(set(a[a.company_id.isin(anydef)].company)),
                       "none_of_definition_period_source": sorted(set(a[a.company_id.isin(none)].company))}}


METRICS = [("ARR", "ARR"), ("run_rate", "Run rate"), ("annualized_revenue", "Annualized revenue"),
           ("revenue", "Plain revenue")]


def _reason_group(r):
    r = (r or "").lower()
    for key, lab in [("target", "future target"), ("hypothetical", "example or hypothetical"),
                     ("example", "example or hypothetical"), ("calculator", "example or hypothetical"),
                     ("scenario", "example or hypothetical"), ("formula", "example or hypothetical"),
                     ("customer", "customers' revenue"), ("portfolio", "customers' revenue"),
                     ("stripe users", "customers' revenue"), ("another", "another company"),
                     ("guest author", "another company"), ("founder", "founder's past company"),
                     ("market size", "market size or law threshold"), ("law", "market size or law threshold")]:
        if key in r:
            return lab
    return "generic text, product name or rule"


def stats_v2():
    con = connect()
    comp = p4.companies_frame(con)
    ok = comp[comp.status == "ok"]
    den = len(ok)
    u = final_v2(con)
    u = u[u.company_id.isin(set(ok.id))]
    acc = u[u.is_own_company_revenue == "yes"]
    upper = u[u.is_own_company_revenue.isin(["yes", "unsure"])]
    fig_cos = set(acc[acc.claim_type == "figure"].company_id)
    any_cos = set(acc.company_id)
    up_fig = set(upper[upper.claim_type == "figure"].company_id)
    up_any = set(upper.company_id)
    fa = acc[acc.company_id.isin(fig_cos) & (acc.claim_type == "figure")]
    non_usd = sorted(set(fa[fa.currency != "USD"].company))
    usd_cos = set(fa[fa.currency == "USD"].company_id)
    names = lambda ids: sorted(set(comp[comp.id.isin(ids)].name))
    spot = read_spot()
    s5 = reviewed_v2(con)
    unc = s5[s5.review_pass == "phase5_unclear"]
    p4yes = set(s5[(s5.review_pass != "phase5_unclear") & (s5.phase4_verdict == "yes")].company)
    newcos = sorted(set(unc[unc.is_own_company_revenue == "yes"].company) - p4yes)
    changed = s5[s5.phase4_verdict.isin(["yes", "unsure"]) & (s5.claim_type != "figure")]
    growth_pattern = s5[s5.phase4_verdict.isin(["yes", "unsure"]) & (s5.claim_type == "growth_only")]
    groups = acc.groupby("group_id")
    metric = {lab: len(set(fa[fa.metric_type == m].company_id)) for m, lab in METRICS}
    retry = json.loads(p4.RETRY_FILE.read_text()) if p4.RETRY_FILE.exists() else {}
    excluded = comp[comp.status == "excluded"]
    st = {
        "generated_at": now(),
        "denominator": {
            "companies_crawled_ok": den,
            "companies_in_final_list": len(comp),
            "status_counts": comp.status.value_counts().to_dict(),
            "how_built": "Four public lists (YC AI-tagged, Bessemer AI 100, Forbes AI 50, a16z Top 100 gen AI apps), "
                         "merged by domain, product domains merged into the parent company, unresolvable domains "
                         "dropped (961). Denominator = companies whose homepage was fetched with readable text. "
                         f"Not in it: {int((comp.status == 'dead').sum())} dead or parked, {len(excluded)} excluded "
                         "(JS-only or blocked after basic, render_js, bypass and render_js+wait).",
            "excluded_domains": sorted(excluded.domain),
            "excluded_retry_recovered": sorted(v["domain"] for v in retry.values() if v["recovered"]),
        },
        "headline_figure_companies": {
            "definition": "companies with at least one accepted own-revenue claim that states an amount in a currency "
                          "(claim_type = figure)",
            "count": len(fig_cos), "pct_of_denominator": pct(len(fig_cos), den),
            "with_usd_figure": len(usd_cos),
            "figure_only_in_non_usd_currency": [n for n in non_usd if n not in set(comp[comp.id.isin(usd_cos)].name)],
            "non_usd_note": "KRW and EUR figures are counted as figures but not converted to dollars.",
            "companies_with_non_usd_figure": non_usd,
            "names": names(fig_cos),
        },
        "secondary_any_own_revenue_statement": {
            "definition": "companies with any accepted own-revenue statement, including growth-only lines and "
                          "metric headings without a currency amount",
            "count": len(any_cos), "pct_of_denominator": pct(len(any_cos), den),
            "not_in_headline": names(any_cos - fig_cos),
        },
        "disclosure_of_figure_companies": disclosure(acc, fig_cos),
        "metric_split_of_figure_companies (a company can use several)": metric,
        "metric_run_rate_or_annualized": len(set(fa[fa.metric_type.isin(["run_rate", "annualized_revenue"])].company_id)),
        "upper_bound_including_unsure": {"figure_companies": len(up_fig), "pct": pct(len(up_fig), den),
                                         "any_statement_companies": len(up_any),
                                         "unsure_claims": int((u.is_own_company_revenue == "unsure").sum()),
                                         "added_by_unsure": names(up_any - any_cos)},
        "spot_check": {"rows": len(spot), "agree": int((spot.human == "agree").sum()),
                       "disagree": int((spot.human == "disagree").sum()),
                       "result": f"{int((spot.human == 'agree').sum())} of {len(spot)} agree",
                       "disagreements": [f"{r.company}: {r.reason}" for r in spot[spot.human == 'disagree'].itertuples()],
                       "pattern": "growth statement with no revenue amount (growth_only)",
                       "accepted_claims_rechecked": int(s5.phase4_verdict.isin(["yes", "unsure"]).sum()),
                       "verdicts_changed_growth_only": len(growth_pattern),
                       "growth_only_claims": [f"{r.company}: {r.sentence[:80]}" for r in growth_pattern.itertuples()],
                       "other_non_figure_retagged": int(len(changed) - len(growth_pattern)),
                       "companies_leaving_headline": names(set(s5[s5.phase4_verdict == "yes"].company_id) - fig_cos)},
        "unclear_claims_pass": {"reviewed": len(unc),
                                "accepted": int((unc.is_own_company_revenue == "yes").sum()),
                                "rejected": int((unc.is_own_company_revenue == "no").sum()),
                                "unsure": int((unc.is_own_company_revenue == "unsure").sum()),
                                "new_companies": newcos,
                                "new_companies_in_headline": sorted(set(newcos) & set(names(fig_cos)))},
        "claims": {"raw_claim_rows": int(con.execute("SELECT COUNT(*) FROM claims k JOIN companies c ON "
                                                     "c.id=k.company_id WHERE c.in_final_list=1").fetchone()[0]),
                   "unique_claims": len(p4.unique_claims(con)),
                   "reviewed_unique": int(u.is_own_company_revenue.ne("not_reviewed").sum()),
                   "accepted_unique": len(acc),
                   "accepted_after_merging_duplicates": groups.ngroups,
                   "accepted_by_claim_type": acc.claim_type.value_counts().to_dict(),
                   "accepted_groups_by_claim_type": groups.claim_type.agg(lambda x: "figure" if (x == "figure").any() else x.iloc[0]).value_counts().to_dict(),
                   "dating_of_accepted_unique": {"page date": int((acc.date_method == "page date").sum()),
                                                 "Wayback first-seen": int((acc.date_method == "Wayback first-seen").sum()),
                                                 "undated": int(acc.date_method.isna().sum())},
                   "dating_note": "Page dates can be update dates, not first publication. Wayback first-seen is the "
                                  "earliest archived copy holding the text (<= 8 snapshots per page). No trend claim "
                                  "is supported by these dates."},
        "by_source_list": {},
    }
    q = " FROM pages p JOIN companies c ON c.id=p.company_id WHERE c.in_final_list=1"
    opt = lambda o: "basic" if o in (None, "basic") else ("render_js" if "render_js" in o else "bypass")
    by_opt = {}
    for o, n in con.execute("SELECT options_used, COUNT(*)" + q + " AND html_path IS NOT NULL GROUP BY 1"):
        by_opt[opt(o)] = by_opt.get(opt(o), 0) + n
    wb = json.loads(p4.WAYBACK_FILE.read_text()) if p4.WAYBACK_FILE.exists() else {}
    st["crawl"] = {
        "page_records": con.execute("SELECT COUNT(*)" + q).fetchone()[0],
        "pages_fetched_ok": con.execute("SELECT COUNT(*)" + q + " AND html_path IS NOT NULL").fetchone()[0],
        "posts_fetched_ok": con.execute("SELECT COUNT(*)" + q + " AND html_path IS NOT NULL AND page_type='post'"
                                        ).fetchone()[0],
        "ok_pages_by_option": by_opt,
        "render_js_with_wait": con.execute("SELECT COUNT(*)" + q + " AND html_path IS NOT NULL AND options_used "
                                           "LIKE '%wait%'").fetchone()[0],
        "paid_attempts": con.execute("SELECT COALESCE(SUM(paid_attempts),0) FROM pages").fetchone()[0],
        "paid_cap": 1200,
        "wayback_pages_checked": sum(1 for v in wb.values() if v.get("result")),
        "wayback_requests_cached": sum(len(v.get("snapshots", {})) + 1 for v in wb.values()),
    }
    st["claims"]["rejection_reasons_unclear_pass"] = unc[unc.is_own_company_revenue == "no"].rejection_reason.map(
        _reason_group).value_counts().to_dict()
    for key, label in p4.LISTS.items():
        sub = ok[ok.source.str.split(";").map(lambda s: key in s)]
        n = len(fig_cos & set(sub.id))
        st["by_source_list"][label] = {"crawled_ok": len(sub), "figure_companies": n, "pct": pct(n, len(sub))}
    return st, u


def cmd_stats():
    st, u = stats_v2()
    (EXPORTS / "final_stats_v2.json").write_text(json.dumps(st, indent=2, default=str, ensure_ascii=False),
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
    pd.DataFrame(flat, columns=["metric", "value"]).to_csv(EXPORTS / "final_stats_v2.csv", index=False,
                                                           encoding="utf-8")
    cols = REVIEW_OUT_COLS + ["definition_kind", "period_calendar", "date", "date_method", "first_seen_wayback",
                              "wayback_note"]
    u[cols].to_csv(EXPORTS / "claims_reviewed_v2.csv", index=False, encoding="utf-8")
    print(json.dumps({k: v for k, v in st.items() if k not in ("denominator",)}, indent=1, default=str,
                     ensure_ascii=False))


# ---- charts -----------------------------------------------------------------------------------------
INK, INK2, GRID, BLUE, PALE = p4.INK, p4.INK2, p4.GRID, p4.BLUE, p4.PALE


def _plt():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({"font.family": "DejaVu Sans", "figure.facecolor": "white"})
    return plt


def _bars(ax, labels, values, texts, xmax):
    y = list(range(len(labels)))[::-1]
    ax.barh(y, values, color=BLUE, height=0.55)
    ax.set_yticks(y, labels, fontsize=17, color=INK)
    for yi, v, t in zip(y, values, texts):
        ax.text(v + xmax * 0.02, yi, t, va="center", fontsize=16, color=INK)
    ax.set_xlim(0, xmax * 1.35)
    for s in ("top", "right", "left", "bottom"):
        ax.spines[s].set_visible(False)
    ax.set_xticks([])
    ax.tick_params(length=0)


def _head(fig, title, sub):
    fig.text(0.05, 0.975, title, fontsize=24, fontweight="bold", color=INK, va="top")
    fig.text(0.05, 0.975 - 0.032 * (title.count("\n") + 1) - 0.01, sub, fontsize=15, color=INK2, va="top")


def _foot(fig, text):
    fig.text(0.05, 0.015, text, fontsize=12.5, color=INK2, va="bottom")


def cmd_charts(stats="final_stats_v2.json", claims="claims_reviewed_v2.csv"):
    plt = _plt()
    st = json.loads((EXPORTS / stats).read_text(encoding="utf-8"))
    out = FINAL / "charts"
    out.mkdir(parents=True, exist_ok=True)
    den = st["denominator"]["companies_crawled_ok"]
    h = st["headline_figure_companies"]
    n = h["count"]
    d = st["disclosure_of_figure_companies"]
    foot = ("Own websites only (homepage, linked pages, up to 15 posts per company).\n"
            "LLM review, human spot check 18 of 20 agree. Data: arr-audit " + stats)
    foot = foot.replace("18 of 20 agree", st["spot_check"]["result"])

    # 1: share + disclosure (portrait, mobile)
    fig = plt.figure(figsize=(9, 12))
    _head(fig, "Few AI company websites state\ntheir own revenue",
          f"{n} of {den} crawled websites ({h['pct_of_denominator']}%) give a\nrevenue figure in dollars or another currency")
    a1 = fig.add_axes([0.05, 0.70, 0.9, 0.06])
    a1.barh([0], [100], color=PALE, height=0.6)
    a1.barh([0], [100 * n / den], color=BLUE, height=0.6)
    a1.set_xlim(0, 100); a1.set_yticks([]); a1.set_xticks([0, 50, 100], ["0%", "50%", "100%"])
    a1.tick_params(length=0, labelsize=14, colors=INK2)
    for s in a1.spines.values():
        s.set_visible(False)
    fig.text(0.05, 0.62, f"What the {n} companies disclose", fontsize=19, fontweight="bold", color=INK)
    rows = [("Date with a year\nin the claim" if "phase7" in st else
             "Date in the claim text" if "period_calendar_phase5_rule" in d else "Calendar date or 'as of'",
             d["period_calendar_date_or_as_of"]["count"]),
            ("Any period", d["period_any"]["count"]),
            ("Explain own calculation", d["explain_own_calculation"]["count"]),
            ("Outside source", d["outside_source"]["count"]),
            ("No period of any kind,\nno definition, no source" if "phase7" in st else "None of these",
             d["none_of_definition_period_source"]["count"])]
    a2 = fig.add_axes([0.40, 0.14, 0.55, 0.45])
    _bars(a2, [r[0] for r in rows], [r[1] for r in rows],
          ["none found" if (r[0] == "Outside source" and r[1] == 0 and "phase6" in st) else f"{r[1]} of {n}"
           for r in rows], n)
    _foot(fig, foot)
    fig.savefig(out / "1_share_and_disclosure.png", dpi=120)
    plt.close(fig)

    # 2: metric word
    m = st["metric_split_of_figure_companies (a company can use several)"]
    fig = plt.figure(figsize=(9, 9))
    _head(fig, "Which revenue word do they use?",
          f"Companies with a revenue figure (n = {n}).\nA company can use more than one word.")
    ax = fig.add_axes([0.36, 0.2, 0.59, 0.55])
    _bars(ax, list(m), list(m.values()), [f"{v} of {n}" for v in m.values()], n)
    _foot(fig, "Run rate and annualized revenue scale up a short period;\nARR usually means contracted "
               "subscriptions. Data: arr-audit")
    fig.savefig(out / "2_metric_type.png", dpi=120)
    plt.close(fig)

    # 3: largest stated figures, ties shown as one row
    u = pd.read_csv(EXPORTS / claims)
    f = u[(u.is_own_company_revenue == "yes") & (u.claim_type == "figure") & (u.currency == "USD")]
    top = f.sort_values("revenue_usd", ascending=False).drop_duplicates("company")
    # Rank by amount; when the 15th place falls inside a tie, the whole tie is shown (no tie-break by date).
    import textwrap
    rows, shown, big_ties = [], 0, []
    for amt, g in top.groupby("revenue_usd", sort=False):
        if shown >= 15:
            break
        cos = sorted(g.company, key=str.lower)
        if len(cos) == 1:
            rows.append((cos[0], amt, p4._fmt_usd(amt)))
        elif len(cos) <= 3:
            rows.append((",\n".join(cos), amt, f"{p4._fmt_usd(amt)} each (tie)"))
        else:
            rows.append((f"{len(cos)} companies", amt, f"{p4._fmt_usd(amt)} each (tie)"))
            big_ties.append((amt, cos))
        shown += len(cos)
    fig = plt.figure(figsize=(9, 15))
    _head(fig, "Largest revenue figures stated\non company websites",
          f"{shown} companies, ranked by their largest stated\nfigure in USD. Ties share one bar. "
          "As stated,\nnot verified. Metrics differ (ARR, run rate...).")
    ax = fig.add_axes([0.36, 0.19, 0.59, 0.62])
    vals = [r[1] / 1e6 for r in rows]
    _bars(ax, [r[0] for r in rows], vals, [r[2] for r in rows], max(vals))
    tie_txt = "".join(f"Tie at {p4._fmt_usd(a)}: " + "\n".join(textwrap.wrap(", ".join(c), 62)) + "\n"
                      for a, c in big_ties)
    _foot(fig, tie_txt + "One figure per company (its largest). Sentences and URLs:\n"
                         "claims_public.csv. Data: arr-audit")
    fig.savefig(out / "3_top_by_amount.png", dpi=120)
    plt.close(fig)
    print(f"charts written to {out}; chart 3 rows: {[(r[0], r[2]) for r in rows]}")


# ---- Step 6 package ------------------------------------------------------------------------------
def cmd_package(claims="claims_reviewed_v2.csv", data_files=None):
    FINAL.mkdir(parents=True, exist_ok=True)
    (FINAL / "data").mkdir(exist_ok=True)
    u = pd.read_csv(EXPORTS / claims)
    pcol = "period_strict" if "period_strict" in u else "period_calendar"
    acc = u[u.is_own_company_revenue == "yes"].copy()
    # one row per merged claim; keep the sentence with a period, else the longest; list every page
    acc["_score"] = (acc.gives_period == "yes").astype(int) * 1000 + acc.sentence.str.len().clip(upper=999)
    acc = acc.sort_values(["group_id", "_score"], ascending=[True, False])
    rows = []
    for gid, g in acc.groupby("group_id", sort=False):
        r = g.iloc[0]
        urls = list(dict.fromkeys(";".join(g.page_urls.fillna(g.page_url)).split(";")))
        cut = r.sentence if len(r.sentence) < 300 else r.sentence[:296].rsplit(" ", 1)[0] + " ..."
        dated = g.dropna(subset=["date"]).sort_values("date")
        rows.append({"company": r.company, "domain": r.domain, "claim_type": "figure" if (g.claim_type == "figure").any() else r.claim_type,
                     "metric_type": r.metric_type,
                     "stated_amount": (p4._fmt_usd(r.revenue_usd) if pd.notna(r.revenue_usd) else
                                       (f"{r.currency} {r.native_amount:,.0f}" if pd.notna(r.native_amount) else None)),
                     "currency": r.currency,
                     "sentence": cut, "page_url": r.page_url, "other_pages": ";".join(x for x in urls if x != r.page_url),
                     "copies_merged": len(g),
                     "explains_own_calculation": "yes" if (g.definition_kind == "own_method").any() else "no",
                     "includes_definition_line": "yes" if (g.gives_definition == "yes").any() else "no",
                     ("period_in_claim_text" if pcol == "period_strict" else "period_calendar"): "yes" if g[pcol].astype(bool).any() else "no",
                     "period_any": "yes" if (g.gives_period == "yes").any() else "no",
                     "outside_source": "yes" if (g.gives_source == "yes").any() else "no",
                     "date": dated.iloc[0].date if len(dated) else None,
                     "date_label": dated.iloc[0].date_method if len(dated) else "undated"})
    pub = pd.DataFrame(rows).sort_values(["company", "date"])
    pub.to_csv(FINAL / "claims_public.csv", index=False, encoding="utf-8")
    for name in data_files or ["final_stats_v2.json", "final_stats_v2.csv", "claims_reviewed_v2.csv",
                               "unclear_reviewed.csv", "spot_check_20.csv", "companies.csv"]:
        shutil.copy2(EXPORTS / name, FINAL / "data" / name)
    print(f"claims_public.csv: {len(pub)} merged claims from {len(acc)} accepted unique sentences, "
          f"{pub.company.nunique()} companies; data copies: {len(list((FINAL / 'data').iterdir()))}")


def main():
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd")
    a = ap.parse_args()
    fn = globals().get(f"cmd_{a.cmd}")
    if not fn:
        sys.exit(f"unknown command {a.cmd}")
    fn()


if __name__ == "__main__":
    main()
