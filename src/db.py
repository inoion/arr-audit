"""SQLite storage. All writes happen from the main thread.

Phase 2 changes (migrated in place, old data kept):
  pages: unique key is now (company_id, url) so many 'post' rows fit; new columns published_date, parent_page_id
  claims: new columns subject, published_date
  companies: new columns in_final_list, list_status, yc_team_size
Phase 3 changes:
  companies: aliases (extra domains merged into this row, ";"-joined), dead_reason
  pages: paid_attempts (paid requests made for this page; used for the total PAID_FETCH_CAP budget),
         attempts (every request made for this page, e.g. "basic->403, {...}->200"; appended on retries)
  companies: crawl_done (time the Phase 3 crawl finished this company's batch)
Phase 4 changes:
  claims: context (claim sentence with 2 sentences before and 3 after), definition_words / period_words /
          source_words / press_words (the text that triggered each flag, for review)
  new pages are stored gzip-compressed (.html.gz) to keep data/ small; read_html() reads both kinds
"""
import gzip
import hashlib
import sqlite3
from datetime import datetime, timezone

from .config import DATA, DB_PATH, RAW

SCHEMA = """
CREATE TABLE IF NOT EXISTS companies (
    id INTEGER PRIMARY KEY,
    name TEXT,
    domain TEXT UNIQUE,
    source TEXT,
    source_url TEXT,
    added_at TEXT,
    in_final_list INTEGER DEFAULT 0,
    list_status TEXT,
    yc_team_size INTEGER,
    aliases TEXT,
    dead_reason TEXT,
    crawl_done TEXT
);
CREATE TABLE IF NOT EXISTS pages (
    id INTEGER PRIMARY KEY,
    company_id INTEGER REFERENCES companies(id),
    page_type TEXT,
    url TEXT,
    fetched_at TEXT,
    status_code INTEGER,
    options_used TEXT,
    html_path TEXT,
    error TEXT,
    published_date TEXT,
    parent_page_id INTEGER,
    paid_attempts INTEGER DEFAULT 0,
    attempts TEXT,
    UNIQUE(company_id, url)
);
CREATE TABLE IF NOT EXISTS claims (
    id INTEGER PRIMARY KEY,
    company_id INTEGER REFERENCES companies(id),
    page_id INTEGER REFERENCES pages(id),
    raw_text TEXT,
    matched_pattern TEXT,
    amount_text TEXT,
    has_definition INTEGER,
    has_period INTEGER,
    has_source INTEGER,
    extracted_at TEXT,
    subject TEXT,
    published_date TEXT
);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _cols(con, table):
    return {r[1] for r in con.execute(f"PRAGMA table_info({table})")}


def _migrate(con):
    _rebuild_pages(con)
    # companies / claims / pages: add missing columns
    for table, cols in {"companies": {"in_final_list": "INTEGER DEFAULT 0", "list_status": "TEXT",
                                      "yc_team_size": "INTEGER", "aliases": "TEXT", "dead_reason": "TEXT",
                                      "crawl_done": "TEXT"},
                        "pages": {"paid_attempts": "INTEGER DEFAULT 0", "attempts": "TEXT"},
                        "claims": {"subject": "TEXT", "published_date": "TEXT", "context": "TEXT",
                                   "definition_words": "TEXT", "period_words": "TEXT", "source_words": "TEXT",
                                   "press_words": "TEXT"}}.items():
        have = _cols(con, table)
        for c, t in cols.items():
            if c not in have:
                con.execute(f"ALTER TABLE {table} ADD COLUMN {c} {t}")
    con.commit()


def _rebuild_pages(con):
    # pages: Phase 1 had UNIQUE(company_id, page_type) -> rebuild table with UNIQUE(company_id, url)
    sql = con.execute("SELECT sql FROM sqlite_master WHERE name='pages'").fetchone()[0]
    if "UNIQUE(company_id, page_type)" in sql:
        con.executescript("""
            ALTER TABLE pages RENAME TO pages_old;
            CREATE TABLE pages (
                id INTEGER PRIMARY KEY, company_id INTEGER REFERENCES companies(id), page_type TEXT,
                url TEXT, fetched_at TEXT, status_code INTEGER, options_used TEXT, html_path TEXT,
                error TEXT, published_date TEXT, parent_page_id INTEGER, UNIQUE(company_id, url));
            INSERT INTO pages(id, company_id, page_type, url, fetched_at, status_code, options_used, html_path, error)
              SELECT id, company_id, page_type, url, fetched_at, status_code, options_used, html_path, error FROM pages_old;
            DROP TABLE pages_old;
        """)
    con.commit()


def connect() -> sqlite3.Connection:
    DATA.mkdir(parents=True, exist_ok=True)
    RAW.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH, timeout=60)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")  # lets reports read while a crawl is writing
    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "pages" in tables:
        _migrate(con)
    con.executescript(SCHEMA)
    return con


def add_company(con, name, domain, source, source_url, **extra) -> bool:
    """Insert if the domain is new; if it exists, append the source. Returns True if inserted."""
    row = con.execute("SELECT id, source FROM companies WHERE domain=?", (domain,)).fetchone()
    if row:
        srcs = row["source"].split(";")
        if source not in srcs:
            con.execute("UPDATE companies SET source=? WHERE id=?", (";".join(srcs + [source]), row["id"]))
        return False
    con.execute(
        "INSERT INTO companies(name, domain, source, source_url, added_at, yc_team_size) VALUES (?,?,?,?,?,?)",
        (name, domain, source, source_url, now(), extra.get("yc_team_size")),
    )
    return True


def page_by_type(con, company_id, page_type):
    """Single-page types (homepage/pricing/about/blog/press)."""
    return con.execute("SELECT * FROM pages WHERE company_id=? AND page_type=? ORDER BY id LIMIT 1",
                       (company_id, page_type)).fetchone()


def page_by_url(con, company_id, url):
    return con.execute("SELECT * FROM pages WHERE company_id=? AND url=?", (company_id, url)).fetchone()


def delete_page(con, page_id):
    con.execute("DELETE FROM claims WHERE page_id=?", (page_id,))
    con.execute("DELETE FROM pages WHERE id=?", (page_id,))
    con.commit()


def _file_name(page_type, url):
    if page_type == "post":
        return f"post_{hashlib.sha1(url.encode()).hexdigest()[:12]}.html.gz"
    return f"{page_type}.html.gz"


def read_html(html_path: str) -> str:
    p = DATA.parent / html_path
    if p.suffix == ".gz":
        return gzip.decompress(p.read_bytes()).decode("utf-8")
    return p.read_text(encoding="utf-8")


def save_page(con, company_id, page_type, url, result: dict, parent_page_id=None, published_date=None):
    html_path = None
    if result.get("html") and result.get("ok"):
        d = RAW / str(company_id)
        d.mkdir(parents=True, exist_ok=True)
        p = d / _file_name(page_type, url)
        p.write_bytes(gzip.compress(result["html"].encode("utf-8"), 6))
        old = p.with_suffix("")  # an older uncompressed copy of the same page
        if old.suffix == ".html" and old.exists():
            old.unlink()
        html_path = str(p.relative_to(DATA.parent))
    con.execute(
        """INSERT INTO pages(company_id, page_type, url, fetched_at, status_code, options_used, html_path, error,
                             published_date, parent_page_id, paid_attempts, attempts)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
           ON CONFLICT(company_id, url) DO UPDATE SET page_type=excluded.page_type, fetched_at=excluded.fetched_at,
             status_code=excluded.status_code, options_used=excluded.options_used,
             html_path=excluded.html_path, error=excluded.error,
             published_date=excluded.published_date, parent_page_id=excluded.parent_page_id,
             paid_attempts=pages.paid_attempts + excluded.paid_attempts,
             attempts=COALESCE(pages.attempts || '; ', '') || excluded.attempts""",
        (company_id, page_type, url, now(), result.get("status_code"), result.get("options_label"),
         html_path, result.get("error"), published_date, parent_page_id, result.get("paid_attempts", 0),
         ", ".join(result.get("attempts") or [])),
    )
    con.commit()


def paid_attempts_used(con) -> int:
    return con.execute("SELECT COALESCE(SUM(paid_attempts), 0) FROM pages").fetchone()[0]
