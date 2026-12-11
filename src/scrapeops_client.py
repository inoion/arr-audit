"""ScrapeOps Proxy API wrapper.

Parameters used are only ones seen in the docs (read before writing this):
https://scrapeops.io/docs/web-scraping-proxy-api-aggregator/getting-started/api-basics/
https://scrapeops.io/docs/web-scraping-proxy-api-aggregator/advanced-functionality/anti-bot-bypass/
  - endpoint: GET https://proxy.scrapeops.io/v1/   with api_key, url
  - render_js=true            (headless browser, paid)
  - residential=true          (residential proxies, paid)  [not used in the default ladder]
  - bypass=generic_level_1    (anti-bot bypass, 10 credits, paid)
  - docs: proxy retries up to 2 min, so client timeout must be >= 120 s
  - docs: 200 and 404 both count as successful requests
The API does not document a "final URL" field for the default response, so we record the
requested URL as the final URL (final_url_confirmed=False).

Cost rule: always try the plain basic request first; only escalate to a paid option if
basic fails. A "fail" is: non-200/404 status, a network error, or a 200 page with almost
no visible text (likely a JS-only shell or a block page).

Phase 3:
  - CONCURRENCY (.env, default 10) parallel requests, through an adaptive limiter: on an HTTP 429
    from ScrapeOps, or when the API-level failure rate over the last 40 requests goes above 50%
    (network errors / 5xx / 429; a target 404 or thin page is NOT counted), the limit is halved
    (min 2) and new requests pause 30 s. After 100 calm requests it goes back up by 1. Every change
    is logged.
  - PAID_FETCH_CAP is a TOTAL budget: paid attempts already stored in the DB (pages.paid_attempts)
    count against it (set_paid_base). Once reached, basic fetches carry on; pages that would need a
    paid retry are marked skipped_cap. Nothing loops.
"""
import json
import random
import threading
import time
from collections import Counter, deque
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests

from .config import concurrency, get_api_key, paid_fetch_cap, redact
from .text import visible_text

ENDPOINT = "https://proxy.scrapeops.io/v1/"
TIMEOUT = 130  # seconds; docs say set at least 2 minutes
MIN_VISIBLE_CHARS = 200

# Escalation ladder: first entry is the free/basic request, the rest are paid options.
LADDER = [
    {},
    {"render_js": "true"},
    {"bypass": "generic_level_1"},
]


def _label(opts: dict) -> str:
    return "basic" if not opts else json.dumps(opts, sort_keys=True)


class AdaptiveLimiter:
    """Caps in-flight requests; shrinks on 429 / failure spikes, grows back slowly."""

    def __init__(self, max_limit):
        self.max = max_limit
        self.limit = max_limit
        self.inflight = 0
        self.pause_until = 0.0
        self.window = deque(maxlen=40)
        self.calm = 0
        self.cv = threading.Condition()
        self.log = print
        self.events = []

    def acquire(self):
        with self.cv:
            while self.inflight >= self.limit:
                self.cv.wait(1)
            self.inflight += 1
        wait = self.pause_until - time.time()
        if wait > 0:
            time.sleep(wait)

    def release(self, api_fail: bool, was_429: bool):
        with self.cv:
            self.inflight -= 1
            self.window.append(api_fail)
            rate = sum(self.window) / len(self.window)
            if was_429 or (len(self.window) >= 20 and rate > 0.5):
                new = max(2, self.limit // 2)
                why = "HTTP 429" if was_429 else f"API failure rate {rate:.0%} over last {len(self.window)}"
                if new < self.limit or time.time() > self.pause_until:
                    msg = f"BACKOFF: {why}; concurrency {self.limit} -> {new}, pausing 30s"
                    self.log(msg)
                    self.events.append(msg)
                self.limit = new
                self.pause_until = time.time() + 30
                self.window.clear()
                self.calm = 0
            else:
                self.calm += 1
                if self.calm >= 100 and self.limit < self.max:
                    self.limit += 1
                    self.calm = 0
                    self.log(f"RECOVER: concurrency -> {self.limit}")
            self.cv.notify_all()


LIMITER = AdaptiveLimiter(concurrency())


def fetch(url: str, retries: int = 2, **opts) -> dict:
    """One ScrapeOps request with the given documented options.

    Retries with exponential backoff on network errors/timeouts and HTTP 429.
    Returns dict: ok, status_code, final_url, html, options_used, options_label, error.
    """
    key = get_api_key()
    params = {"api_key": key, "url": url, **opts}
    out = {"ok": False, "status_code": None, "final_url": url, "final_url_confirmed": False,
           "html": None, "options_used": opts, "options_label": _label(opts), "error": None}
    for attempt in range(retries + 1):
        LIMITER.acquire()
        api_fail = was_429 = False
        try:
            r = requests.get(ENDPOINT, params=params, timeout=TIMEOUT)
            out["status_code"] = r.status_code
            was_429 = r.status_code == 429
            api_fail = was_429 or r.status_code >= 500
            if was_429 and attempt < retries:
                time.sleep(2 ** attempt * 3 + random.random())
                continue
            if r.status_code in (200, 404):
                out["html"] = r.text
                out["ok"] = r.status_code == 200
                out["error"] = None if out["ok"] else "target returned 404"
            else:
                out["error"] = redact(f"HTTP {r.status_code}: {r.text[:200]}")
            return out
        except requests.RequestException as e:
            # requests errors can contain the full proxy URL (with the key) -> redact
            out["error"] = redact(f"{type(e).__name__}: {e}")[:300]
            api_fail = True
            if attempt < retries:
                time.sleep(2 ** attempt * 3 + random.random())
        finally:
            LIMITER.release(api_fail, was_429)
    return out


def _is_good(res: dict) -> bool:
    if not res["ok"]:
        return False
    return len(visible_text(res["html"])) >= MIN_VISIBLE_CHARS


# ---- per-run counters (thread-safe) -------------------------------------------------
# PAID_FETCH_CAP (from .env, default 300) limits paid ATTEMPTS per run. Docs say failed
# requests are not charged, so counting attempts is conservative.
_lock = threading.Lock()
RUN = {"paid_attempts": 0, "paid_base": 0, "skipped_cap": 0, "by_option": Counter()}  # by_option[(label, outcome)]


def reset_run_counters():
    with _lock:
        RUN["paid_attempts"] = 0
        RUN["skipped_cap"] = 0
        RUN["by_option"] = Counter()


def set_paid_base(n: int):
    """Paid attempts already spent in earlier runs (from the DB); they count against the cap."""
    with _lock:
        RUN["paid_base"] = n


def paid_budget_left() -> int:
    with _lock:
        return max(0, paid_fetch_cap() - RUN["paid_base"] - RUN["paid_attempts"])


def _take_paid_slot() -> bool:
    with _lock:
        if RUN["paid_base"] + RUN["paid_attempts"] >= paid_fetch_cap():
            return False
        RUN["paid_attempts"] += 1
        return True


def _outcome(res, good):
    """ok | 404 | thin (200 but almost no text) | error (no usable response; per docs not charged)."""
    if good:
        return "ok"
    if res["status_code"] == 404:
        return "404"
    if res["status_code"] == 200:
        return "thin"
    return "error"


def _record(label, outcome):
    with _lock:
        RUN["by_option"][(label, outcome)] += 1


def fetch_smart(url: str) -> dict:
    """Basic first; escalate along LADDER only when the previous step failed.
    Adds 'paid' (bool), 'attempts' (labels tried) and 'skipped_cap' (bool)."""
    attempts = []
    res = None
    skipped_cap = False
    for i, opts in enumerate(LADDER):
        if i > 0 and not _take_paid_slot():
            skipped_cap = True
            with _lock:
                RUN["skipped_cap"] += 1
            break
        res = fetch(url, **opts)
        good = _is_good(res)
        _record(res["options_label"], _outcome(res, good))
        attempts.append(f"{res['options_label']}->{res['status_code']}")
        if good:
            break
        if res["status_code"] == 404:  # page genuinely missing; paying won't help
            break
    res["attempts"] = attempts
    res["paid_attempts"] = sum(1 for a in attempts if not a.startswith("basic"))
    res["paid"] = bool(res["options_used"])
    res["skipped_cap"] = skipped_cap and not _is_good(res)
    if not _is_good(res) and res["ok"]:
        res["ok"] = False
        res["error"] = (res["error"] or "") + " too little visible text"
    if res["skipped_cap"]:
        res["error"] = "skipped_cap"
    elif not res["ok"] and res["error"]:
        res["error"] = f"{res['error']} | tried: {', '.join(attempts)}"
    return res


def fetch_iter(items):
    """items: list of (key, url). Yields (key, result) as each finishes, so pages are saved one by one
    (keeps memory low). Parallelism is CONCURRENCY threads, throttled by LIMITER."""
    with ThreadPoolExecutor(max_workers=LIMITER.max) as ex:
        futs = {ex.submit(fetch_smart, url): key for key, url in items}
        for f in as_completed(futs):
            yield futs[f], f.result()


def fetch_many(urls: list[str]) -> dict[str, dict]:
    """Fetch many URLs in parallel with fetch_smart (kept for small callers)."""
    return {u: r for u, r in fetch_iter([(u, u) for u in dict.fromkeys(urls)])}
