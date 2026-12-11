"""Recompute every headline number from the exported files and print PASS or FAIL.

    python src/verify_numbers.py

No network and no API key needed. Reads only data/exports/:
companies_v5.csv, claims_reviewed_v5.csv, company_check_28_v5.csv, spot_check_20.csv, final_stats_v5.json.
Each number is recomputed from the rows, then compared with the published value and with final_stats_v5.json.
Exit code 1 if any check fails.
"""
import json
import sys
from pathlib import Path

import pandas as pd

EXPORTS = Path(__file__).resolve().parent.parent / "data" / "exports"


def pct(n, d):
    return round(100 * n / d, 1) if d else None


def main():
    co = pd.read_csv(EXPORTS / "companies_v5.csv", dtype=str).fillna("")
    u = pd.read_csv(EXPORTS / "claims_reviewed_v5.csv", dtype=str).fillna("")
    cc = pd.read_csv(EXPORTS / "company_check_28_v5.csv", dtype=str).fillna("")
    spot = pd.read_csv(EXPORTS / "spot_check_20.csv", dtype=str).fillna("")
    st = json.loads((EXPORTS / "final_stats_v5.json").read_text(encoding="utf-8"))
    d = st["disclosure_of_figure_companies"]

    status = co.status.value_counts().to_dict()
    ok = co[co.status == "ok"]
    den = len(ok)
    yc = int(ok.sources.str.split(";").apply(lambda s: "yc" in s).sum())

    acc = u[u.is_own_company_revenue == "yes"]
    fig = acc[acc.claim_type == "figure"]
    F = set(fig.company)
    n = len(F)
    a = acc[acc.company.isin(F)]  # disclosure uses all accepted claims of the figure companies
    by = lambda mask: set(a[mask].company)
    per, anydef, src = by(a.gives_period == "yes"), by(a.gives_definition == "yes"), by(a.gives_source == "yes")
    own = by(a.definition_kind == "own_method")
    none = F - per - anydef - src
    dated = set(cc[cc.counts_for_date_in_text.str.startswith("yes")].company)
    metric = {m: len(set(fig[fig.metric_type == m].company)) for m in ["ARR", "run_rate", "annualized_revenue", "revenue"]}
    rr = len(set(fig[fig.metric_type.isin(["run_rate", "annualized_revenue"])].company))
    agree = int(spot.human_verdict.str.lower().str.startswith("agree").sum())
    hc = int(cc.human_check.str.strip().str.lower().str.startswith("yes").sum())

    # (name, recomputed, published, value in final_stats_v5.json)
    checks = [
        ("Final list", len(co), 961, st["denominator"]["companies_in_final_list"]),
        ("Dead or parked", status.get("dead", 0), 11, st["denominator"]["status_counts"]["dead"]),
        ("Excluded (JS-only or blocked)", status.get("excluded", 0), 11, st["denominator"]["status_counts"]["excluded"]),
        ("Denominator (crawled OK)", den, 939, st["denominator"]["companies_crawled_ok"]),
        ("State a currency figure for own revenue", n, 28, st["headline_figure_companies"]["count"]),
        ("  as % of 939", pct(n, den), 3.0, st["headline_figure_companies"]["pct_of_denominator"]),
        ("Date with a year in the claim sentence or paragraph", len(dated), 10, d["period_calendar_date_or_as_of"]["count"]),
        ("  as % of 28", pct(len(dated), n), 35.7, d["period_calendar_date_or_as_of"]["pct_of_base"]),
        ("Any period", len(per), 24, d["period_any"]["count"]),
        ("Explains its own calculation", len(own), 1, d["explain_own_calculation"]["count"]),
        ("Any definition line", len(anydef), 2, d["include_any_definition_line"]["count"]),
        ("Cite an outside source", len(src), 0, d["outside_source"]["count"]),
        ("No period, no definition, no source", len(none), 4, d["none_of_definition_period_source"]["count"]),
        ("ARR", metric["ARR"], 21, st["metric_split_of_figure_companies (a company can use several)"]["ARR"]),
        ("Run rate", metric["run_rate"], 7, st["metric_split_of_figure_companies (a company can use several)"]["Run rate"]),
        ("Annualized revenue", metric["annualized_revenue"], 5,
         st["metric_split_of_figure_companies (a company can use several)"]["Annualized revenue"]),
        ("Plain revenue", metric["revenue"], 0,
         st["metric_split_of_figure_companies (a company can use several)"]["Plain revenue"]),
        ("Run rate or annualized", rr, 10, st["metric_run_rate_or_annualized"]),
        ("Any own-revenue statement (incl. growth-only)", len(set(acc.company)), 34,
         st["secondary_any_own_revenue_statement"]["count"]),
        ("Human spot check: agree of 20", agree, 18, st["spot_check"]["agree"]),
        ("Human company check: confirmed of 28", hc, 28, st["phase7"]["human_company_check"]["confirmed"]),
        ("YC companies in the sample", yc, 787, st["denominator"]["yc_crawled_ok"]),
        ("  YC share %", pct(yc, den), 83.8, st["denominator"]["yc_pct_of_sample"]),
    ]
    fails = 0
    print(f"{'Number':52} {'recomputed':>10} {'published':>10} {'stats':>8}  result")
    for name, mine, pub, js in checks:
        ok_ = mine == pub == js
        fails += not ok_
        print(f"{name:52} {str(mine):>10} {str(pub):>10} {str(js):>8}  {'PASS' if ok_ else 'FAIL'}")
    print(f"\n{len(checks) - fails} PASS, {fails} FAIL")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
