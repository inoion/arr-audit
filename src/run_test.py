"""Test run: crawl a small set of companies -> extract claims -> print tables.

    python -m src.run_test [--n 10] [--retry-failed]

Test set = companies that already have stored pages (the Phase 1 ten), so re-runs compare like
with like. If none exist yet, the first n companies of the final list are used.
Every stage is resumable (stored pages skipped; extraction re-parses stored HTML only).
"""
import argparse
import sqlite3

import pandas as pd

from .config import DATA, get_api_key, paid_fetch_cap
from .crawl import crawl
from .db import connect
from .extract import extract_all
from .scrapeops_client import RUN, reset_run_counters

PHASE1_DB = DATA / "arr_audit_phase1_backup.db"


def test_companies(con, n):
    rows = con.execute("SELECT * FROM companies WHERE id IN (SELECT DISTINCT company_id FROM pages) "
                       "ORDER BY id").fetchall()
    if not rows:
        rows = con.execute("SELECT * FROM companies WHERE in_final_list=1 ORDER BY id LIMIT ?", (n,)).fetchall()
    return rows[:n]


def phase1_numbers(domains):
    if not PHASE1_DB.exists():
        return None
    p1 = sqlite3.connect(PHASE1_DB)
    q = ",".join("?" * len(domains))
    ids = [r[0] for r in p1.execute(f"SELECT id FROM companies WHERE domain IN ({q})", domains)]
    qi = ",".join("?" * len(ids))
    pages = p1.execute(f"SELECT COUNT(*), SUM(html_path IS NOT NULL) FROM pages WHERE company_id IN ({qi})", ids).fetchone()
    claims = p1.execute(f"SELECT COUNT(*) FROM claims WHERE company_id IN ({qi})", ids).fetchone()[0]
    return {"pages_attempted": pages[0], "pages_ok": pages[1], "posts_ok": 0, "claims": claims}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=10)
    ap.add_argument("--retry-failed", action="store_true")
    args = ap.parse_args()

    get_api_key()  # stops early (clear message) if the key is missing or .env.example holds a key
    con = connect()
    companies = test_companies(con, args.n)
    ids = [c["id"] for c in companies]
    qi = ",".join("?" * len(ids))
    print(f"== Crawl {len(companies)} companies: " + ", ".join(c["domain"] for c in companies))
    print(f"   PAID_FETCH_CAP = {paid_fetch_cap()} paid attempts per run")

    reset_run_counters()
    stats = crawl(con, companies, retry_failed=args.retry_failed)
    print("\n== Crawl stats this run")
    for k, v in stats.items():
        print(f"  {k}: {len(v) if isinstance(v, list) else v}")
    print(f"  pages with no match (not found): {', '.join(stats['not_linked']) or '-'}")
    print(f"  skipped because paid cap reached: {RUN['skipped_cap']}")

    print("\n== Fetches by option this run (every attempt)")
    if RUN["by_option"]:
        t = pd.DataFrame([{"option": k[0], "outcome": k[1], "count": v} for k, v in RUN["by_option"].items()])
        print(t.pivot_table(index="option", columns="outcome", values="count", aggfunc="sum", fill_value=0).to_string())
    else:
        print("  (no fetches this run; everything already stored)")

    print("\n== Extract")
    parsed, errors, total = extract_all(con, ids)
    print(f"  pages parsed {parsed}, parse errors {errors}, claims {total}")

    pages = pd.read_sql_query(f"SELECT * FROM pages WHERE company_id IN ({qi})", con, params=ids)
    ok = pages["html_path"].notna()
    paid_ok = ok & pages["options_used"].fillna("basic").ne("basic")
    print("\n== Stored pages for the test set (all runs)")
    print(pages.assign(ok=ok).groupby("page_type")["ok"].agg(attempted="count", ok="sum").to_string())
    print(f"  options used on OK pages: {pages[ok]['options_used'].value_counts().to_dict()}  (paid: {int(paid_ok.sum())})")
    print(f"  posts with a published date: {int(pages[(pages.page_type == 'post') & ok]['published_date'].notna().sum())}"
          f" of {int(((pages.page_type == 'post') & ok).sum())}")

    claims = pd.read_sql_query(f"""
        SELECT c.name, p.page_type, k.subject, k.matched_pattern, k.amount_text, k.has_definition AS d,
               k.has_period AS p, k.has_source AS s, k.published_date, k.raw_text, p.url
        FROM claims k JOIN companies c ON c.id=k.company_id JOIN pages p ON p.id=k.page_id
        WHERE k.company_id IN ({qi}) ORDER BY c.id, p.id""", con, params=ids)
    print(f"\n== Claims: {len(claims)} total, {claims['raw_text'].nunique()} unique sentences")
    print("  by subject:", claims["subject"].value_counts().to_dict())
    print("  by company:", claims.groupby("name").size().to_dict())
    print("  labels: definition", int(claims.d.sum()), "| period", int(claims.p.sum()), "| source", int(claims.s.sum()))

    p1 = phase1_numbers([c["domain"] for c in companies])
    if p1:
        p2 = {"pages_attempted": len(pages), "pages_ok": int(ok.sum()),
              "posts_ok": int(((pages.page_type == "post") & ok).sum()), "claims": len(claims)}
        print("\n== Phase 1 vs Phase 2 (same companies)")
        print(pd.DataFrame({"phase1": p1, "phase2": p2}).to_string())

    if len(claims):
        pd.set_option("display.width", 250)
        pd.set_option("display.max_colwidth", 140)
        print("\n" + claims.drop(columns=["url"]).to_string(index=False))


if __name__ == "__main__":
    main()
