"""Phase 7: human company check, final decisions, v4 files. Earlier exports are not touched.

    python -m src.run_phase7 human     # read human_check in company_check_28.csv (stops if any is empty)
    python -m src.run_phase7 stats     # final_stats_v4.json/.csv, claims_reviewed_v4.csv, period_strict_v4.csv,
                                       #   company_check_28_v4.csv
    python -m src.run_phase7 archive   # copy the Phase 6 texts/charts/claims_public.csv to report/final/archive_v3/,
                                       #   move v2 copies out of report/final/data/ into report/final/archive_v2/data/
    python -m src.run_phase7 charts    # report/final/charts (from v4)
    python -m src.run_phase7 package   # report/final/claims_public.csv (+ currency_source) and data copies
    python -m src.build_texts          # report/final/*.md from final_stats_v4.json

Date rule (Phase 7, strict and consistent): a month, quarter or fiscal year counts only with a year. A full date,
a month with a year, a quarter or fiscal year with a year, an ISO date, or a year tied to the figure inside the
claim sentence ("closed 2025", "in 2026") counts, in the claim sentence or its own HTML paragraph. "As of" counts
only through the date with a year that follows it. Exclusions as in Phase 6 (page metadata, listing dates, bylines,
headers, glued listing text, dates of a founding, launch or funding round).
"""
import json
import re
import shutil
import sys

import pandas as pd

from . import run_phase5 as p5
from . import run_phase6 as p6
from .extract import MONTHS

EXPORTS, FINAL = p5.EXPORTS, p5.FINAL
CHECK = EXPORTS / "company_check_28.csv"
ARCHIVE_V2, ARCHIVE_V3 = FINAL / "archive_v2", FINAL / "archive_v3"

STRICT_V4 = re.compile(
    rf"\b(?:{MONTHS})\b\.?(?:\s+\d{{1,2}}(?!\d)(?:st|nd|rd|th)?)?,?\s+20[0-3]\d\b"  # month (+ day) + year
    r"|\b\d{1,2}\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?,?\s+20[0-3]\d\b"
    r"|\b(?:Q[1-4]|H[12])\s*(?:'\d\d|20[0-3]\d)\b|\b(?:FY|fiscal(?: year)?)\s?(?:'\d\d|20[0-3]\d|\d\d)\b"
    r"|\b20\d\d-[01]\d-[0-3]\d\b", re.I)
TIMELINE = re.compile(r"timeline", re.I)
YEAR = re.compile(r"\b20[0-3]\d\b")


def human():
    c = pd.read_csv(CHECK, dtype=str).fillna("")
    hv = c.human_check.str.strip()
    if (hv == "").any():
        sys.exit(f"human_check empty in {int((hv == '').sum())} rows: {c[hv == ''].company.tolist()}; stopping")
    c["verdict"] = ["yes" if v.lower().startswith("yes") else "no" if v.lower().startswith("no") else "unreadable"
                    for v in hv]
    if (c.verdict == "unreadable").any():
        sys.exit(f"unreadable human_check: {c[c.verdict == 'unreadable'][['company', 'human_check']].values.tolist()}")
    c["reason"] = [v.split(":", 1)[1].strip() if d == "no" and ":" in v else "" for v, d in zip(hv, c.verdict)]
    return c


def cmd_human():
    c = human()
    no = c[c.verdict == "no"]
    print(f"{int((c.verdict == 'yes').sum())} of {len(c)} confirmed; no: {no[['company', 'reason']].values.tolist()}")
    if len(no) >= 3:
        sys.exit("3 or more 'no': do not finalize; re-review similar companies first")


def stats_v4():
    c = human()
    no = c[c.verdict == "no"]
    if len(no) >= 3:
        sys.exit("3 or more 'no' in the human check: not finalizing")
    if len(no):  # not reached in this run (0 'no'); would need a per-company override before finalizing
        sys.exit(f"'no' verdicts to apply: {no.company.tolist()}; add them to the review before finalizing")
    old = p6.STRICT
    p6.STRICT = STRICT_V4
    try:
        st, u = p6.stats_v3()
    finally:
        p6.STRICT = old
    d = st["disclosure_of_figure_companies"]
    d["period_calendar_date_or_as_of"]["rule"] = (
        "strict (Phase 7): a full date, a month, quarter or fiscal year WITH a year, or a year tied to the figure, "
        "inside a figure claim's own sentence or its HTML paragraph; a month or quarter with no year does not count; "
        "page metadata, listing dates, bylines and headers do not count")
    fig = u[(u.is_own_company_revenue == "yes") & (u.claim_type == "figure")]
    strict_cos = set(fig[fig.period_strict.astype(bool)].company)
    tl = sorted(set(fig[fig.period_evidence.fillna("").str.contains(TIMELINE)
                        & fig.period_evidence.fillna("").str.contains(YEAR)].company) - strict_cos)
    n = st["headline_figure_companies"]["count"]
    v3 = json.loads((EXPORTS / "final_stats_v3.json").read_text(encoding="utf-8"))
    st["phase7"] = {
        "human_company_check": {"rows": len(c), "confirmed": int((c.verdict == "yes").sum()),
                                "no": [f"{r.company}: {r.reason}" for r in no.itertuples()],
                                "notes": [f"{r.company}: {r.human_check}" for r in c.itertuples()
                                          if r.human_check.strip().lower() != "yes"],
                                "verdicts_changed": 0},
        "period_strict_v3": v3["disclosure_of_figure_companies"]["period_calendar_date_or_as_of"]["count"],
        "period_strict_v4": len(strict_cos),
        "period_dropped_v3_to_v4": sorted(set(v3["disclosure_of_figure_companies"]["_names"]["period_strict"])
                                         - strict_cos),
        "period_with_timeline_headings": {"count": len(strict_cos) + len(tl), "pct_of_base": p5.pct(len(strict_cos) + len(tl), n),
                                          "added_companies": tl,
                                          "rule": "also counts a dated timeline heading (with a year) on an about "
                                                  "page, in a separate HTML element from the figure"},
        "none_label": "no period of any kind, no definition, no source",
        "gamma_currency_source": "icon",
    }
    d["_names"]["period_strict"] = sorted(strict_cos)
    return st, u, c


def cmd_stats():
    st, u, c = stats_v4()
    (EXPORTS / "final_stats_v4.json").write_text(json.dumps(st, indent=2, default=str, ensure_ascii=False),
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
    pd.DataFrame(flat, columns=["metric", "value"]).to_csv(EXPORTS / "final_stats_v4.csv", index=False, encoding="utf-8")
    cols = p5.REVIEW_OUT_COLS + ["definition_kind", "period_calendar", "period_strict", "period_strict_words",
                                 "period_strict_where", "date", "date_method", "first_seen_wayback", "wayback_note"]
    u[cols].to_csv(EXPORTS / "claims_reviewed_v4.csv", index=False, encoding="utf-8")
    f = u[(u.is_own_company_revenue == "yes") & (u.claim_type == "figure")]
    f[["company", "claim_id", "period_calendar", "period_evidence", "period_strict", "period_strict_words",
       "period_strict_where", "sentence", "page_url"]].sort_values(["company", "claim_id"]).to_csv(
        EXPORTS / "period_strict_v4.csv", index=False, encoding="utf-8")
    # company check v4: same rows and human_check, counts_for_date_in_text recomputed
    out = pd.read_csv(CHECK, dtype=str).fillna("")
    col = {}
    for co, g in f.groupby("company"):
        h = g[g.period_strict.astype(bool)]
        col[co] = ("yes: " + "; ".join(dict.fromkeys(w for x in h.period_strict_words.dropna() for w in x.split("; ")))
                   if len(h) else "no")
    out["counts_for_date_in_text"] = out.company.map(col)
    out.to_csv(EXPORTS / "company_check_28_v4.csv", index=False, encoding="utf-8")
    p7 = st["phase7"]
    print(json.dumps({k: v for k, v in p7.items()}, indent=1, ensure_ascii=False))
    changed = out.merge(pd.read_csv(CHECK, dtype=str)[["company", "counts_for_date_in_text"]], on="company",
                        suffixes=("", "_v3"))
    changed = changed[changed.counts_for_date_in_text != changed.counts_for_date_in_text_v3]
    print("counts_for_date_in_text changed:")
    print(changed[["company", "counts_for_date_in_text_v3", "counts_for_date_in_text"]].to_string())


def cmd_archive():
    ARCHIVE_V3.mkdir(parents=True, exist_ok=True)
    (ARCHIVE_V3 / "charts").mkdir(exist_ok=True)
    for n in ["headline_numbers.md", "drafts.md", "method_note.md", "claims_public.csv"]:
        if (FINAL / n).exists() and not (ARCHIVE_V3 / n).exists():
            shutil.copy2(FINAL / n, ARCHIVE_V3 / n)
    for p in (FINAL / "charts").glob("*.png"):
        if not (ARCHIVE_V3 / "charts" / p.name).exists():
            shutil.copy2(p, ARCHIVE_V3 / "charts" / p.name)
    (ARCHIVE_V2 / "data").mkdir(parents=True, exist_ok=True)
    moved = []
    for p in (FINAL / "data").glob("*_v2.*"):
        shutil.move(str(p), str(ARCHIVE_V2 / "data" / p.name))
        moved.append(p.name)
    print(f"archive_v3: {sorted(x.name for x in ARCHIVE_V3.rglob('*') if x.is_file())}; moved to archive_v2/data: {moved}")


def cmd_charts():
    p5.cmd_charts(stats="final_stats_v4.json", claims="claims_reviewed_v4.csv")


def cmd_package():
    p5.cmd_package(claims="claims_reviewed_v4.csv",
                   data_files=["final_stats_v3.json", "final_stats_v3.csv", "claims_reviewed_v3.csv",
                               "period_strict_v3.csv", "final_stats_v4.json", "final_stats_v4.csv",
                               "claims_reviewed_v4.csv", "period_strict_v4.csv", "company_check_28.csv",
                               "company_check_28_v4.csv", "unclear_reviewed.csv", "spot_check_20.csv", "companies.csv"])
    pub = pd.read_csv(FINAL / "claims_public.csv")
    gamma = (pub.company == "Gamma") & (pub.claim_type == "figure")
    pub.insert(pub.columns.get_loc("currency") + 1, "currency_source",
               ["icon" if g else ("text" if isinstance(c, str) else None) for g, c in zip(gamma, pub.currency)])
    pub.to_csv(FINAL / "claims_public.csv", index=False, encoding="utf-8")
    print(f"currency_source: {pub.currency_source.value_counts(dropna=False).to_dict()}")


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
