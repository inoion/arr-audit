"""Build the final company list (no crawl).  python -m src.build_list

Steps:
1. Pull Bessemer AI 100, Forbes AI 50, cleaned a16z Top 100, YC AI (yc-oss JSON).
2. Forbes rows without a website: first match the name (case/punctuation-insensitive) against
   names already pulled from Bessemer/a16z; if no match, resolve by Wikidata (official website, property P856).
   Search the company name; take the first hit whose description looks like a company
   (company/startup/software/AI/technology/...) and that has a P856 value. Else 'unresolved' (skipped).
3. YC: status=Active with a website, then keep team_size >= CUTOFF or top_company. CUTOFF is the
   smallest value in YC_CUTOFFS that keeps the total list <= TARGET_MAX (aim ~800-1,000).
4. Dedupe by domain (sources joined with ';'). Drop entries whose domain does not resolve in DNS.
   (Parked pages are detected later, at crawl time, from homepage text.)
5. Store: companies.in_final_list=1 for kept rows; list_status says why others were dropped.
"""
import re
import socket
import time
from concurrent.futures import ThreadPoolExecutor

import requests

from . import company_lists as cl
from .db import connect, now
from .text import norm_domain

TARGET_MAX = 1000
YC_CUTOFFS = [3, 4, 5, 6, 7, 8, 10, 12, 15, 20, 25, 30, 50]
WIKIDATA = "https://www.wikidata.org/w/api.php"
WD_HEADERS = {"User-Agent": "arr-audit-research-script/0.2 (python-requests)"}
COMPANY_WORDS = ("company", "startup", "software", "artificial intelligence", " ai ", "ai ", "technology",
                 "business", "developer", "firm", "platform", "provider", "manufacturer", "enterprise",
                 "robotics", "biotech", "laboratory", "lab")


def _wd(params, tries=4):
    """Wikidata GET with polite pacing and backoff on 429/5xx/non-JSON."""
    for i in range(tries):
        time.sleep(1.0 + 2 ** i - 1)
        r = requests.get(WIKIDATA, headers=WD_HEADERS, timeout=30, params={**params, "format": "json"})
        if r.status_code == 200 and r.headers.get("content-type", "").startswith("application/json"):
            return r.json()
    raise RuntimeError(f"wikidata HTTP {r.status_code}")


def _key(name):
    return re.sub(r"[^a-z0-9]", "", re.sub(r"\b(ai|inc|labs?)\b", "", name.lower()))


def wikidata_website(name: str):
    """Return (domain, qid) or (None, reason)."""
    try:
        hits = _wd({"action": "wbsearchentities", "search": name, "language": "en", "type": "item",
                    "limit": 7}).get("search", [])
        if not hits:
            return None, "no wikidata match"
        ids = [h["id"] for h in hits]
        ents = _wd({"action": "wbgetentities", "ids": "|".join(ids), "props": "claims|descriptions",
                    "languages": "en"}).get("entities", {})
        for h in hits:
            e = ents.get(h["id"], {})
            desc = " " + (e.get("descriptions", {}).get("en", {}).get("value", "") or "").lower() + " "
            sites = e.get("claims", {}).get("P856", [])
            if not sites or not any(w in desc for w in COMPANY_WORDS):
                continue
            val = sites[0]["mainsnak"].get("datavalue", {}).get("value")
            dom = norm_domain(val or "")
            if dom and not cl._blocked(dom):
                return dom, h["id"]
        return None, "no company-like match with official website"
    except Exception as e:
        return None, f"wikidata error: {e}"


def resolves(domain: str) -> bool:
    try:
        socket.getaddrinfo(domain, 443)
        return True
    except OSError:
        return False


def main():
    from .config import get_api_key
    get_api_key()  # network step: stop early with a clear message if the key is missing
    con = connect()
    socket.setdefaulttimeout(8)
    report, entries = {}, {}  # entries: domain -> dict

    def add(c):
        d = c["domain"]
        e = entries.setdefault(d, {"name": c["name"], "domain": d, "sources": [], "source_url": c["source_url"],
                                   "team_size": c.get("team_size")})
        if c["source"] not in e["sources"]:
            e["sources"].append(c["source"])
        if e["name"] == d and c["name"] != d:
            e["name"] = c["name"]

    # 1-2. curated lists
    for key, fn in (("bessemer_ai100", cl.bessemer), ("forbes_ai50", cl.forbes), ("a16z_top100", cl.a16z)):
        try:
            rows, note = fn()
        except Exception as ex:
            report[key] = f"FAILED {type(ex).__name__}: {str(ex)[:150]}"
            continue
        resolved = by_name = unresolved = 0
        known = {_key(e["name"]): d for d, e in entries.items()}
        for c in rows:
            if not c["domain"] and _key(c["name"]) in known:  # same name already on Bessemer/a16z
                c["domain"] = known[_key(c["name"])]
                by_name += 1
            elif not c["domain"]:  # Forbes rows without a website field
                dom, info = wikidata_website(c["name"])
                if dom:
                    c["domain"] = dom
                    resolved += 1
                else:
                    unresolved += 1
                    print(f"  forbes unresolved: {c['name']} ({info}) -> skipped")
                    continue
            add(c)
        report[key] = note + (f"; matched by name to Bessemer/a16z {by_name}, wikidata resolved {resolved}, unresolved {unresolved}" if key == "forbes_ai50" else "")

    # 3. YC with a cutoff chosen to keep the total near TARGET_MAX
    yc_rows, yc_note = cl.yc()
    curated = set(entries)
    chosen_cut = YC_CUTOFFS[-1]
    for cut in YC_CUTOFFS:
        keep = {c["domain"] for c in yc_rows if c["team_size"] >= cut or c["top_company"]}
        if len(curated | keep) <= TARGET_MAX:
            chosen_cut = cut
            break
    yc_keep = [c for c in yc_rows if c["team_size"] >= chosen_cut or c["top_company"]]
    for c in yc_keep:
        add(c)
    report["yc"] = f"{yc_note}; cutoff team_size >= {chosen_cut} (or top_company) -> {len(yc_keep)}"

    # 4. DNS check
    doms = list(entries)
    with ThreadPoolExecutor(max_workers=32) as ex:
        ok = dict(zip(doms, ex.map(resolves, doms)))
    dead = [d for d in doms if not ok[d]]

    # 5. store
    con.execute("UPDATE companies SET in_final_list=0")
    for d, e in entries.items():
        status = "ok" if ok[d] else "dns_fail"
        src = ";".join(e["sources"])
        row = con.execute("SELECT id FROM companies WHERE domain=?", (d,)).fetchone()
        if row:
            con.execute("UPDATE companies SET name=?, source=?, source_url=?, in_final_list=?, list_status=?, "
                        "yc_team_size=? WHERE id=?",
                        (e["name"], src, e["source_url"], int(ok[d]), status, e["team_size"], row["id"]))
        else:
            con.execute("INSERT INTO companies(name, domain, source, source_url, added_at, in_final_list, "
                        "list_status, yc_team_size) VALUES (?,?,?,?,?,?,?,?)",
                        (e["name"], d, src, e["source_url"], now(), int(ok[d]), status, e["team_size"]))
    con.execute("UPDATE companies SET list_status='not_selected' WHERE in_final_list=0 AND (list_status IS NULL OR list_status='ok')")
    con.commit()

    print("\nSources:")
    for k, v in report.items():
        print(f"  {k:15} {v}")
    print(f"\nDNS failures dropped: {len(dead)}" + (f" ({', '.join(dead[:15])}{' ...' if len(dead) > 15 else ''})" if dead else ""))
    print("\nFinal list counts (a company can be in several sources):")
    for k in ("bessemer_ai100", "forbes_ai50", "a16z_top100", "yc"):
        n = con.execute("SELECT COUNT(*) FROM companies WHERE in_final_list=1 AND (';'||source||';') LIKE ?",
                        (f"%;{k};%",)).fetchone()[0]
        print(f"  {k:15} {n}")
    multi = con.execute("SELECT COUNT(*) FROM companies WHERE in_final_list=1 AND source LIKE '%;%'").fetchone()[0]
    total = con.execute("SELECT COUNT(*) FROM companies WHERE in_final_list=1").fetchone()[0]
    print(f"  in 2+ sources   {multi}\n  TOTAL           {total}")


if __name__ == "__main__":
    main()
