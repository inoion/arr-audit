"""Phase 3: pilot, full crawl, extraction and export. Every stage is resumable.

    python -m src.run_phase3 pilot     # seeded random 50 from the final list -> crawl + extract + PASS/FAIL
    python -m src.run_phase3 full      # all remaining final-list companies, batches of 100, then extract + export
    python -m src.run_phase3 extract   # re-parse all stored HTML (no network)
    python -m src.run_phase3 export    # write data/exports/{companies.csv, claims.csv, stats.json}

Logs: data/crawl_progress.log (one line per batch + throttle events), data/crawl_detail.log (every page).
Pilot pass rule: no crash AND basic failure rate < 20% AND paid attempts < 15% of pages attempted.
Credits estimate (guess where marked): basic 1 credit per 200/404 response; bypass=generic_level_1 10 credits
(from the docs); render_js assumed 10 credits (NOT confirmed). Failed requests are not charged (docs).
"""
import argparse
import json
import os
import random
import re
import sys
import time
import traceback

import pandas as pd

from .config import DATA, get_api_key, paid_fetch_cap
from .crawl import crawl
from .db import connect, now, paid_attempts_used
from .extract import extract_all
from .scrapeops_client import LIMITER, RUN, reset_run_counters, set_paid_base

PROGRESS = DATA / "crawl_progress.log"
DETAIL = DATA / "crawl_detail.log"
PILOT_IDS = DATA / "pilot_ids.json"
PILOT_RESULT = DATA / "pilot_result.json"
RUNINFO = DATA / "phase3_run.json"
EXPORTS = DATA / "exports"
PILOT_N, PILOT_SEED, BATCH = 50, 42, 200  # batch raised from 100 so 200 parallel requests stay busy
CREDITS = {"basic": 1, '{"render_js": "true"}': 10, '{"bypass": "generic_level_1"}': 10}
ATTEMPT = re.compile(r'(basic|\{[^}]*\})->(\w+)')

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


def _append(path, msg):
    with open(path, "a", encoding="utf-8") as f:
        f.write(msg + "\n")


def progress(msg):
    line = f"{now()} {msg}"
    print(line, flush=True)
    _append(PROGRESS, line)


def detail(msg):
    _append(DETAIL, msg)


def runinfo(**kw):
    info = json.loads(RUNINFO.read_text()) if RUNINFO.exists() else {}
    info.update(kw)
    RUNINFO.write_text(json.dumps(info, indent=2))
    return info


# ---- numbers from the DB (so they survive restarts) -----------------------------------
def attempt_rows(con, ids=None):
    """One row per request made: option label, outcome (ok/404/thin/error), credits (estimate)."""
    q = "SELECT company_id, html_path, attempts FROM pages WHERE attempts IS NOT NULL AND attempts != ''"
    out = []
    for r in con.execute(q):
        if ids is not None and r["company_id"] not in ids:
            continue
        groups = [g for g in r["attempts"].split("; ") if g]
        for gi, g in enumerate(groups):
            atts = ATTEMPT.findall(g)
            for ai, (label, status) in enumerate(atts):
                last = gi == len(groups) - 1 and ai == len(atts) - 1
                if status == "200" and last and r["html_path"]:
                    outcome = "ok"
                elif status == "404":
                    outcome = "404"
                elif status == "200":
                    outcome = "thin"
                else:
                    outcome = "error"
                credits = CREDITS.get(label, 10) if status in ("200", "404") else 0
                out.append({"option": "basic" if label == "basic" else ("render_js" if "render_js" in label else "bypass"),
                            "outcome": outcome, "credits": credits})
    return pd.DataFrame(out, columns=["option", "outcome", "credits"])


def page_option(row):
    if isinstance(row["html_path"], str) and row["html_path"]:
        o = row["options_used"] or "basic"
        return "basic" if o == "basic" else ("render_js" if "render_js" in o else "bypass")
    return "skipped_cap" if row["error"] == "skipped_cap" else "failed"


def measure(con, ids):
    ids = set(ids)
    q = ",".join("?" * len(ids))
    pages = pd.read_sql_query(f"SELECT * FROM pages WHERE company_id IN ({q})", con, params=list(ids))
    att = attempt_rows(con, ids)
    basic = att[att.option == "basic"]
    claims = pd.read_sql_query(f"SELECT * FROM claims WHERE company_id IN ({q})", con, params=list(ids))
    comp = pd.read_sql_query(f"SELECT id, list_status FROM companies WHERE id IN ({q})", con, params=list(ids))
    ok = pages["html_path"].notna()
    paid = int(pages["paid_attempts"].fillna(0).sum())
    live = comp[comp.list_status != "dead"]
    return {
        "companies": len(ids),
        "dead": int((comp.list_status == "dead").sum()),
        "pages_attempted": len(pages),
        "pages_ok": int(ok.sum()),
        "posts_ok": int(((pages.page_type == "post") & ok).sum()),
        "pages_per_company": round(len(pages) / max(1, len(ids)), 2),
        "ok_pages_per_live_company": round(int(ok.sum()) / max(1, len(live)), 2),
        "basic_attempts": len(basic),
        "basic_fail_rate": round(float((basic.outcome != "ok").mean()) if len(basic) else 0, 4),
        "basic_fail_rate_excl_404": round(float(basic.outcome.isin(["thin", "error"]).mean()) if len(basic) else 0, 4),
        "basic_outcomes": basic.outcome.value_counts().to_dict(),
        "paid_attempts": paid,
        "paid_share_of_pages": round(paid / max(1, len(pages)), 4),
        "pages_by_option": pages.apply(page_option, axis=1).value_counts().to_dict() if len(pages) else {},
        "skipped_cap": int((pages["error"] == "skipped_cap").sum()),
        "credits_estimate": int(att["credits"].sum()) if len(att) else 0,
        "claims": len(claims),
        "claims_by_subject": claims["subject"].value_counts().to_dict(),
        "companies_with_claim": int(claims["company_id"].nunique()),
        "companies_with_self_claim": int(claims[claims.subject == "self"]["company_id"].nunique()),
    }


# ---- pilot ---------------------------------------------------------------------------
def pilot_ids(con):
    if PILOT_IDS.exists():
        return json.loads(PILOT_IDS.read_text())
    pool = [r["id"] for r in con.execute(
        "SELECT id FROM companies WHERE in_final_list=1 AND list_status='ok' "
        "AND id NOT IN (SELECT DISTINCT company_id FROM pages) ORDER BY id")]
    ids = sorted(random.Random(PILOT_SEED).sample(pool, PILOT_N))
    PILOT_IDS.write_text(json.dumps(ids))
    return ids


def cmd_pilot():
    get_api_key()
    con = connect()
    LIMITER.log = progress
    ids = pilot_ids(con)
    t0 = time.time()
    runinfo(pilot_started=now())
    progress(f"PILOT start: {len(ids)} companies (seed {PILOT_SEED}), CONCURRENCY {LIMITER.max}, "
             f"PAID_FETCH_CAP {paid_fetch_cap()} total, already used {paid_attempts_used(con)}")
    crashed = None
    try:
        rows = con.execute(f"SELECT * FROM companies WHERE id IN ({','.join('?' * len(ids))})", ids).fetchall()
        set_paid_base(paid_attempts_used(con))
        reset_run_counters()
        crawl(con, rows, log=detail)
        con.executemany("UPDATE companies SET crawl_done=? WHERE id=?", [(now(), i) for i in ids])
        con.commit()
        extract_all(con, ids)
    except Exception:
        crashed = traceback.format_exc()
        progress("PILOT CRASH:\n" + crashed)
    m = measure(con, ids)
    m["crashed"] = bool(crashed)
    m["runtime_s"] = round(time.time() - t0)
    m["throttle_events"] = LIMITER.events
    reasons = []
    if crashed:
        reasons.append("crash")
    if m["basic_fail_rate"] >= 0.20:
        reasons.append(f"basic failure rate {m['basic_fail_rate']:.1%} >= 20%")
    if m["paid_share_of_pages"] >= 0.15:
        reasons.append(f"paid attempts {m['paid_share_of_pages']:.1%} of pages >= 15%")
    m["pass"] = not reasons
    m["fail_reasons"] = reasons
    PILOT_RESULT.write_text(json.dumps(m, indent=2))
    runinfo(pilot_finished=now(), pilot_runtime_s=m["runtime_s"])
    progress(f"PILOT {'PASS' if m['pass'] else 'FAIL'}: " + json.dumps(m))
    return 0 if m["pass"] else 2


# ---- full crawl ----------------------------------------------------------------------
def cmd_full(extract_workers):
    get_api_key()
    con = connect()
    LIMITER.log = progress
    ids = [r["id"] for r in con.execute(
        "SELECT id FROM companies WHERE in_final_list=1 AND crawl_done IS NULL ORDER BY id")]
    batches = [ids[i:i + BATCH] for i in range(0, len(ids), BATCH)]
    info = runinfo()
    if "full_started" not in info:
        info = runinfo(full_started=now(), full_started_ts=time.time())
    t0 = time.time()
    progress(f"FULL start: {len(ids)} companies left in {len(batches)} batches of <= {BATCH}; "
             f"CONCURRENCY {LIMITER.max}; paid used so far {paid_attempts_used(con)} of {paid_fetch_cap()}")
    errors = 0
    for bi, batch in enumerate(batches, 1):
        rows = con.execute(f"SELECT * FROM companies WHERE id IN ({','.join('?' * len(batch))})", batch).fetchall()
        set_paid_base(paid_attempts_used(con))
        reset_run_counters()
        tb = time.time()
        try:
            st = crawl(con, rows, log=detail)
        except Exception:
            errors += 1
            progress(f"batch {bi}/{len(batches)} CRASH (will be retried on the next run):\n{traceback.format_exc()}")
            continue
        con.executemany("UPDATE companies SET crawl_done=? WHERE id=?", [(now(), i) for i in batch])
        con.commit()
        done = [r["id"] for r in con.execute("SELECT id FROM companies WHERE in_final_list=1 AND crawl_done IS NOT NULL")]
        m = measure(con, done)
        progress(f"batch {bi}/{len(batches)} done in {time.time() - tb:.0f}s | this batch: pages {st['attempted']}, "
                 f"ok {st['ok']}, failed {st['failed']}, paid {st['paid_attempts']}, skipped_cap {st['skipped_cap']}, "
                 f"dead {st['dead']} | total so far: companies {len(done)}, pages {m['pages_attempted']} "
                 f"(ok {m['pages_ok']}), failures {m['pages_attempted'] - m['pages_ok']}, paid {paid_attempts_used(con)}"
                 f"/{paid_fetch_cap()}, skipped_cap {m['skipped_cap']}, dead {m['dead']}, "
                 f"credits est {m['credits_estimate']} | elapsed {(time.time() - t0) / 60:.1f} min")
    runinfo(full_finished=now(), full_crawl_runtime_s=round(time.time() - info.get("full_started_ts", t0)),
            batch_crashes=errors)
    progress(f"FULL crawl finished ({errors} batch crashes). Extracting...")
    cmd_extract(extract_workers)
    cmd_export()
    progress("ALL DONE")


def cmd_extract(workers):
    con = connect()
    t = time.time()
    parsed, errs, total = extract_all(con, None, workers=workers, progress=progress)
    progress(f"EXTRACT: {parsed} pages parsed, {errs} parse errors, {total} claims, {time.time() - t:.0f}s")
    runinfo(extract_finished=now(), extract_runtime_s=round(time.time() - t))


# ---- export --------------------------------------------------------------------------
UNIT = {"k": 1e3, "thousand": 1e3, "m": 1e6, "mm": 1e6, "million": 1e6, "b": 1e9, "bn": 1e9,
        "billion": 1e9, "trillion": 1e12}


def amount_value(text):
    """Largest $ amount in amount_text, in dollars (None if no $ amount)."""
    best = None
    if not isinstance(text, str):  # pandas gives NaN for empty amount_text
        return None
    for m in re.finditer(r"\$\s?(\d[\d,]*(?:\.\d+)?)\s?([A-Za-z]+)?", text):
        v = float(m.group(1).replace(",", "")) * UNIT.get((m.group(2) or "").lower(), 1)
        best = v if best is None else max(best, v)
    return best


def cmd_export():
    con = connect()
    EXPORTS.mkdir(parents=True, exist_ok=True)
    comp = pd.read_sql_query("SELECT * FROM companies WHERE in_final_list=1", con)
    ids = set(comp["id"])
    pages = pd.read_sql_query("SELECT * FROM pages", con)
    pages = pages[pages.company_id.isin(ids)]
    claims = pd.read_sql_query("""
        SELECT k.*, c.name AS company, c.domain, p.url AS page_url, p.page_type
        FROM claims k JOIN companies c ON c.id=k.company_id JOIN pages p ON p.id=k.page_id
        WHERE c.in_final_list=1 ORDER BY c.id, p.id""", con)

    ok = pages[pages.html_path.notna()]
    g_ok = ok.groupby("company_id")
    home = pages[pages.page_type == "homepage"].set_index("company_id")

    def status(r):
        if r["list_status"] == "dead":
            return "dead"
        if r["id"] in home.index and pd.notna(home.loc[r["id"], "html_path"]):
            return "ok"
        if r["id"] in home.index:
            return "homepage_failed"
        return "not_crawled"

    comp["status"] = comp.apply(status, axis=1)
    comp["pages_attempted"] = comp["id"].map(pages.groupby("company_id").size()).fillna(0).astype(int)
    comp["pages_fetched"] = comp["id"].map(g_ok.size()).fillna(0).astype(int)
    comp["posts_fetched"] = comp["id"].map(ok[ok.page_type == "post"].groupby("company_id").size()).fillna(0).astype(int)
    comp["page_types_found"] = comp["id"].map(g_ok["page_type"].agg(lambda s: ";".join(sorted(set(s))))).fillna("")
    comp["n_claims"] = comp["id"].map(claims.groupby("company_id").size()).fillna(0).astype(int)
    comp["has_any_claim"] = (comp["n_claims"] > 0).astype(int)
    comp["has_self_claim"] = comp["id"].isin(set(claims[claims.subject == "self"].company_id)).astype(int)
    cols = ["name", "domain", "aliases", "source", "status", "dead_reason", "pages_attempted", "pages_fetched",
            "posts_fetched", "page_types_found", "has_any_claim", "has_self_claim", "n_claims"]
    comp[cols].to_csv(EXPORTS / "companies.csv", index=False, encoding="utf-8")

    claims_out = claims.rename(columns={"raw_text": "sentence"})[
        ["company", "domain", "page_url", "page_type", "sentence", "matched_pattern", "amount_text", "subject",
         "has_definition", "has_period", "has_source", "published_date"]]
    claims_out.to_csv(EXPORTS / "claims.csv", index=False, encoding="utf-8")

    attempted = comp[comp.status != "not_crawled"]
    live = comp[comp.status == "ok"]
    selfc = claims[claims.subject == "self"]
    self_u = selfc.drop_duplicates(["company_id", "raw_text"])

    def share(df, col):
        n = len(df)
        return {"count": int(df[col].sum()), "of": n, "pct": round(100 * df[col].sum() / n, 1) if n else None}

    info = runinfo()
    att = attempt_rows(con, ids)
    stats = {
        "generated_at": now(),
        "denominator_note": "Percentages of companies use crawled_ok (homepage fetched, not dead/parked).",
        "companies_in_final_list": len(comp),
        "companies_attempted": len(attempted),
        "crawled_ok": len(live),
        "homepage_failed_not_dead": int((comp.status == "homepage_failed").sum()),
        "dead_or_parked": int((comp.status == "dead").sum()),
        "dead_breakdown": {
            "parked": int(comp.dead_reason.fillna("").str.startswith("parked").sum()),
            "unreachable": int(comp.dead_reason.fillna("").str.startswith("unreachable").sum())},
        "companies_with_any_claim": {"count": int(live.has_any_claim.sum()),
                                     "pct_of_crawled_ok": round(100 * live.has_any_claim.mean(), 1) if len(live) else None},
        "companies_with_self_claim": {"count": int(live.has_self_claim.sum()),
                                      "pct_of_crawled_ok": round(100 * live.has_self_claim.mean(), 1) if len(live) else None},
        "claims_total": len(claims),
        "claims_unique_company_sentence": int(len(claims.drop_duplicates(["company_id", "raw_text"]))),
        "claims_by_subject": claims.subject.value_counts().to_dict(),
        "self_claims_unique_sentences": len(self_u),
        "self_claims_with_definition": share(self_u, "has_definition"),
        "self_claims_with_period": share(self_u, "has_period"),
        "self_claims_with_source": share(self_u, "has_source"),
        "self_claims_with_amount": {"count": int(self_u.amount_text.notna().sum()), "of": len(self_u)},
        "companies_with_self_claim_with_amount": int(live.id.isin(set(self_u[self_u.amount_text.notna()].company_id)).sum()),
        "self_claims_with_none_of_the_three": {
            "count": int(((self_u.has_definition + self_u.has_period + self_u.has_source) == 0).sum()),
            "of": len(self_u)},
        "pages_total": len(pages),
        "pages_fetched_ok": len(ok),
        "posts_fetched_ok": int((ok.page_type == "post").sum()),
        "pages_by_option_used": pages.apply(page_option, axis=1).value_counts().to_dict() if len(pages) else {},
        "requests_by_option_and_outcome": {f"{o}/{r}": int(n) for (o, r), n in
                                           att.groupby(["option", "outcome"]).size().items()} if len(att) else {},
        "paid_attempts_total": int(pages.paid_attempts.fillna(0).sum()),
        "paid_fetch_cap": paid_fetch_cap(),
        "credits_estimate": int(att.credits.sum()) if len(att) else 0,
        "credits_note": "basic 1 per 200/404 response; bypass 10 (docs); render_js 10 (assumed, not confirmed)",
        "runtime": {k: v for k, v in info.items() if "runtime" in k or k.endswith(("started", "finished"))},
    }
    (EXPORTS / "stats.json").write_text(json.dumps(stats, indent=2), encoding="utf-8")

    # top self claims by $ amount (for the summary; not a required export)
    self_u = self_u.assign(usd=self_u.amount_text.map(amount_value)).dropna(subset=["usd"])
    top = self_u.sort_values("usd", ascending=False).head(25)
    top[["company", "domain", "usd", "amount_text", "raw_text", "published_date", "page_url"]].to_csv(
        EXPORTS / "top_self_claims_by_amount.csv", index=False, encoding="utf-8")
    progress(f"EXPORT written to {EXPORTS}: companies {len(comp)}, claims {len(claims)}")
    return stats


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["pilot", "full", "extract", "export"])
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    a = ap.parse_args()
    if a.cmd == "pilot":
        sys.exit(cmd_pilot())
    if a.cmd == "full":
        cmd_full(a.workers)
    elif a.cmd == "extract":
        cmd_extract(a.workers)
    else:
        cmd_export()


if __name__ == "__main__":
    main()
