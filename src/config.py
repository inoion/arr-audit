"""Paths and secrets. The ScrapeOps key comes ONLY from the SCRAPEOPS_API_KEY env var (.env)."""
import os
import re
import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
RAW = DATA / "raw"
DB_PATH = DATA / "arr_audit.db"

# Look for .env in the project folder first, then its parent folder.
for _p in (ROOT / ".env", ROOT.parent / ".env"):
    if _p.exists():
        load_dotenv(_p, override=False)
        break

PLACEHOLDER_WORDS = ("your", "placeholder", "example", "changeme", "xxx")


def _looks_real(value: str) -> bool:
    v = value.strip().strip("\"'")
    if not v or any(w in v.lower() for w in PLACEHOLDER_WORDS):
        return False
    # UUID-like or long token-like values are treated as real keys
    return bool(re.fullmatch(r"[0-9A-Za-z_\-]{20,}", v))


def check_env_example():
    """Refuse to run if .env.example appears to hold a real key. Never shows the value."""
    p = ROOT / ".env.example"
    if not p.exists():
        return
    for line in p.read_text(encoding="utf-8-sig").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            name, value = line.split("=", 1)
            if "KEY" in name.upper() and _looks_real(value):
                sys.exit(f"ERROR: .env.example line '{name.strip()}=...' looks like a real key. "
                         "Move it to .env and put a placeholder in .env.example (value not shown).")


def get_api_key() -> str:
    check_env_example()
    key = os.environ.get("SCRAPEOPS_API_KEY", "").strip()
    if not _looks_real(key):
        sys.exit("ERROR: SCRAPEOPS_API_KEY is not set. Copy .env.example to .env and put your key there.")
    return key


def paid_fetch_cap() -> int:
    try:
        return int(os.environ.get("PAID_FETCH_CAP", "300"))
    except ValueError:
        return 300


def concurrency() -> int:
    """Max parallel ScrapeOps requests (CONCURRENCY in .env, default 10)."""
    try:
        return max(1, int(os.environ.get("CONCURRENCY", "10")))
    except ValueError:
        return 10


def redact(text: str) -> str:
    """Remove the API key from any string before it is printed, logged or stored."""
    key = os.environ.get("SCRAPEOPS_API_KEY", "")
    if key and text:
        text = text.replace(key, "***")
    return text
