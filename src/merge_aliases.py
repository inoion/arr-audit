"""Merge product domains and duplicates into one row per parent company.

    python -m src.merge_aliases

MERGES maps an extra domain -> (parent domain, parent name). For each pair:
  - parent row exists:   the extra row's sources are added to the parent, the extra domain goes in the
                         parent's aliases column, and the extra row (plus any pages/claims) is removed.
  - parent row missing:  the extra row is renamed to the parent domain/name and the old domain becomes
                         its alias (the parent domain must resolve in DNS, else the pair is skipped).
Idempotent: re-running finds nothing left to merge. Every action is printed and appended to
data/merge_aliases.log.
"""
import socket

from .config import DATA
from .db import connect, delete_page, now

MERGES = {
    "chatgpt.com": ("openai.com", "OpenAI"),
    "claude.ai": ("anthropic.com", "Anthropic"),
    "grok.com": ("x.ai", "xAI"),
    "capcut.com": ("bytedance.com", "ByteDance"),
    "doubao.com": ("bytedance.com", "ByteDance"),
    "chat.z.ai": ("z.ai", "Z.ai (Zhipu AI)"),
    "notion.so": ("notion.com", "Notion"),
}


def _resolves(domain):
    try:
        socket.getaddrinfo(domain, 443)
        return True
    except OSError:
        return False


def _add_alias(current, alias):
    items = [a for a in (current or "").split(";") if a]
    return ";".join(items + [alias]) if alias not in items else ";".join(items)


def merge(con, log):
    merged = 0
    for extra, (parent, pname) in MERGES.items():
        x = con.execute("SELECT * FROM companies WHERE domain=?", (extra,)).fetchone()
        if not x:
            continue
        p = con.execute("SELECT * FROM companies WHERE domain=?", (parent,)).fetchone()
        if p:
            srcs = p["source"].split(";")
            srcs += [s for s in x["source"].split(";") if s not in srcs]
            aliases = _add_alias(_add_alias(p["aliases"], extra), x["aliases"] or extra)
            con.execute("UPDATE companies SET source=?, aliases=?, in_final_list=MAX(in_final_list, ?) WHERE id=?",
                        (";".join(srcs), aliases.strip(";"), x["in_final_list"], p["id"]))
            for pg in con.execute("SELECT id FROM pages WHERE company_id=?", (x["id"],)).fetchall():
                delete_page(con, pg["id"])
            con.execute("DELETE FROM companies WHERE id=?", (x["id"],))
            log(f"merged {extra} (id {x['id']}, {x['source']}) into existing {parent} (id {p['id']})")
        else:
            if not _resolves(parent):
                log(f"SKIPPED {extra} -> {parent}: parent domain does not resolve")
                continue
            con.execute("UPDATE companies SET domain=?, name=?, aliases=? WHERE id=?",
                        (parent, pname, _add_alias(x["aliases"], extra), x["id"]))
            for pg in con.execute("SELECT id FROM pages WHERE company_id=?", (x["id"],)).fetchall():
                delete_page(con, pg["id"])  # pages were for the product domain; parent gets crawled fresh
            log(f"renamed {extra} (id {x['id']}) to parent {parent} '{pname}', alias {extra}")
        merged += 1
    con.commit()
    return merged


def main():
    con = connect()
    lines = []

    def log(msg):
        print(msg)
        lines.append(f"{now()} {msg}")
    n = merge(con, log)
    total = con.execute("SELECT COUNT(*) FROM companies WHERE in_final_list=1").fetchone()[0]
    log(f"merges this run: {n}; final list now {total} companies")
    with open(DATA / "merge_aliases.log", "a", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
