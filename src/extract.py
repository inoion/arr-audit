"""Find revenue claims in visible page text and label them.

RULES (kept simple on purpose):
1. Text: visible text only (script/style/noscript/template/svg/iframe/head removed).
   Text is split into lines (block elements), then into sentences on . ! ? followed by space.
2. A sentence is a claim if it matches any PATTERN below. One claim per distinct sentence per page.
   - "on track for", "annualised/annualized" and "run rate" are common in non-revenue text (e.g. a
     cost "run-rate"), so they only count when the same sentence also has a money amount or the
     word revenue/ARR.
   - Phase 3: "annualised/annualized" needs the word revenue/ARR/sales/bookings in the sentence (a money
     amount alone is not enough: "$7.5M in annualized impact" is not a revenue claim).
3. amount_text = every money amount in the sentence ($ / € / £ + number + optional unit), joined by "; ".
4. Labels (Phase 4 windows):
   - has_period / has_source: the claim sentence PLUS the 2 sentences before and the 3 after (same page);
     has_period is also set when the claim's paragraph holds a written date ("March 3, 2026") or "as of".
   - has_definition: the claim sentence PLUS the next 3 sentences, and (Phase 4) the sentence holding the
     definition cue must itself mention ARR / run rate / revenue / annualized. "means" and "refers to"
     count only right after ARR / run rate / revenue ("ARR here means ..."), so "That means healthy
     gross margins" no longer counts.
   The words that fired each flag are stored (definition_words, period_words, source_words).
   has_definition: says HOW the number is computed, via cue words: "defined as", "we define",
                   "calculated as/by", "measured as", "multiplied by 12", ("means"/"refers to": see above),
                   "x 12", "times 12", "monthly ... annualized", "annualizing"; Phase 3 adds
                   "multiplied by <any number>", "x/times 13|52", "we calculate", "is calculated".
                   (Just writing out "annual recurring revenue" is NOT a definition.)
   has_period:     states a time window: "as of", a month name, Q1-Q4, "quarter", a 4-digit year
                   (2000-2039), "FY", "fiscal", "last/trailing 12 (twelve) months", "TTM",
                   "year-end", "end of <month/quarter/year>".
   has_source:     cites where the number comes from: "according to", "reported by", "per <outlet>",
                   "source:", "filing", "10-K", "10-Q", "S-1", "SEC", "audited", "press release",
                   or a news outlet name (Bloomberg, Reuters, The Information, TechCrunch, WSJ,
                   Wall Street Journal, Financial Times, CNBC, Forbes, Axios, The New York Times).
5. subject (who the number is about), judged on the claim sentence; first rule that fires wins:
   a) customer: the words before the first revenue match contain "our customers/clients/users"
      or "customers/clients like|such as"; or the page is a customer story (URL has /customers/,
      /case-stud, /customer-stories/, /stories/).
   b) self: "we"/"our"/"us" or the company's own name (company name or domain stem, e.g.
      "cognition"; Phase 3: also alias domain stems such as "chatgpt" for OpenAI) appears before the revenue match - unless the first Capitalised name there is
      another company AND the sentence has a customer cue (see c), which makes it customer.
   c) other named company: the first Capitalised name before the match (ignoring common
      sentence-start words) is not the company's own name and there is no we/our/own name:
        - customer if the sentence has a customer cue: "with <own name>", "using|uses|use <own
          name>", "on <own name>", "chose <own name>", "powered by", "built on|with", "customer",
          "case study", "switched to", "partner";
        - otherwise third_party.
   d) self if the company's own name, or we/our/us, appears anywhere in the sentence.
   e) otherwise unclear.
   f) Phase 4: quoted_press replaces self when the claim is attributed to a news outlet or journalist:
      the sentence has an attribution cue ("according to", "reported", "told <someone>", "in an interview
      with", "wouldn't comment", "declined to comment", "people familiar") or names a publication
      (Bloomberg, Reuters, TechCrunch, Forbes, ...), or the sentence sits inside a <blockquote> that itself has such a cue (a CEO quote alone does not count), or the page
      says it is a reposted article ("originally published in/on", "this article first appeared").
      quoted_press is NOT counted as the company's own statement.
6. published_date: copied from the page row (page date found by the crawler), else None.
7. Phase 4 text: paragraphs are block elements (p, div, li, h1-h6, blockquote, td, ...); inline tags (a, strong,
   span) no longer break a sentence in two. A paragraph is the unit for the "same paragraph" date rule.
Re-running extraction for a page replaces its claims (no network; cheap and deterministic).
"""
import re

from bs4 import BeautifulSoup

from .db import now, read_html
from .text import HIDDEN_TAGS

AMOUNT = r"[$€£]\s?\d[\d,]*(?:\.\d+)?\s?(?:million|billion|thousand|trillion|mm|MM|bn|BN|k|K|m|M|b|B)?\b\+?"

PATTERNS = {
    "amount_ARR": re.compile(AMOUNT + r"\s+(?:in\s+)?ARR\b"),           # "$100M ARR" (ARR uppercase)
    "ARR_of": re.compile(r"\bARR\s+of\b"),                               # "ARR of $50M"
    "annual_recurring_revenue": re.compile(r"\bannual(?:ized)? recurring revenue\b", re.I),
    "run_rate": re.compile(r"\brun[- ]rate\b", re.I),
    "annualized": re.compile(r"\bannuali[sz](?:ed|ing)\b", re.I),
    "on_track_for": re.compile(r"\bon track (?:for|to)\b", re.I),
    "amount_revenue": re.compile(AMOUNT + r"\s+(?:in\s+)?(?:annual\s+|yearly\s+)?revenues?\b", re.I),
}
NEEDS_MONEY = {"annualized", "on_track_for", "run_rate"}
MONEY_OR_REVENUE = re.compile(AMOUNT + r"|\brevenues?\b|\bARR\b", re.I)
AMOUNT_RE = re.compile(AMOUNT)
REVENUE_WORD = re.compile(r"\brevenues?\b|\bARR\b|\bsales\b|\bbookings\b", re.I)

DEFINITION = re.compile(
    r"defined as|we define|calculated (?:as|by)|measured as|multipl(?:y|ied|ying) by 12"
    r"|\bx ?12\b|times 12|annualizing|annualising|monthly .{0,40}annuali[sz]ed"
    r"|multipl(?:y|ied|ying) (?:it )?by (?:\d+|twelve|thirteen)|\b(?:x|times) ?(?:13|52)\b|we calculate|is calculated", re.I)
DEF_TOPIC = re.compile(r"\bARR\b|run[- ]rate|revenues?\b|annuali[sz]ed|annual recurring", re.I)
DEF_MEANS = re.compile(r"(?:\bARR\b|run[- ]rate|revenues?|annual recurring revenue)\W{0,3}(?:\([^)]{0,40}\)\W{0,3})?"
                       r"(?:here |below |above )?(?:means|refers to|is defined)|by (?:ARR|run[- ]rate|revenue) we mean", re.I)
PRESS = re.compile(
    r"according to|\breported\b|\breports that\b|\btold (?:reporters|the|[A-Z])|in an interview with|wouldn.t comment"
    r"|declined to comment|did not comment|people familiar|sources? familiar|bloomberg|reuters|the information\b"
    r"|techcrunch|\bWSJ\b|wall street journal|financial times|\bCNBC\b|\bforbes\b|\baxios\b|new york times"
    r"|\bfortune\b|business insider|venturebeat|the verge|\bwired\b|sifted|semafor", re.I)
PRESS_PAGE = re.compile(r"originally (?:published|appeared) (?:in|on|by)|this (?:article|story|piece) (?:first |originally )?"
                        r"(?:appeared|was published) (?:in|on)|republished (?:from|with permission)", re.I)
TEXT_DATE = re.compile(r"\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.? \d{1,2},? 20\d\d\b"
                       r"|\b\d{1,2} (?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]* 20\d\d\b"
                       r"|\b20\d\d-[01]\d-[0-3]\d\b|\bas of\b", re.I)
MONTHS = r"jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may(?=\s+\d)|(?<=in )may|(?<=since )may|(?<=of )may|(?<=by )may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?"
PERIOD = re.compile(
    rf"\bas of\b|\b(?:{MONTHS})\b|\bQ[1-4]\b|\bquarter\b|\b20[0-3]\d\b|\bFY\s?\d|\bfiscal\b"
    r"|\b(?:last|trailing|past) (?:12|twelve) months\b|\bTTM\b|\byear[- ]end\b|\bend of (?:the )?(?:year|quarter|month)", re.I)
SOURCE = re.compile(
    r"according to|reported by|\bper (?:the )?(?:bloomberg|reuters|the information|techcrunch|wsj|cnbc|forbes|axios)"
    r"|source:|\bfiling|\b10-[KQ]\b|\bS-1\b|\bSEC\b|\baudited\b|press release"
    r"|bloomberg|reuters|the information|techcrunch|\bWSJ\b|wall street journal|financial times|\bCNBC\b"
    r"|\bforbes\b|\baxios\b|new york times", re.I)

SENT_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9$\"'“])")
BLOCK_TAGS = ["p", "div", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "td", "th", "tr",
              "table", "section", "article", "header", "footer", "nav", "main", "aside", "figcaption", "figure",
              "dt", "dd", "dl", "pre", "form", "button", "label", "hr", "summary", "details", "caption"]
PARA = "\ue000"


def paragraphs(html: str):
    """Visible text as block-level paragraphs, plus the text of every <blockquote> (whitespace-normalised)."""
    soup = BeautifulSoup(html or "", "lxml")
    for t in soup(HIDDEN_TAGS):
        t.decompose()
    for br in soup.find_all("br"):
        br.replace_with(PARA)
    quotes = [re.sub(r"\s+", " ", q.get_text(" ")).strip() for q in soup.find_all("blockquote")]
    for t in soup.find_all(BLOCK_TAGS):
        t.insert_before(PARA)
        t.append(PARA)
    text = soup.get_text("")
    paras = [re.sub(r"\s+", " ", p).strip() for p in text.split(PARA)]
    return [p for p in paras if p], [q for q in quotes if q]


# Phase 5: no split after an abbreviation ("on Dec. 3 about how ..." was cut into "3 about how ...").
ABBREV_END = re.compile(
    r"(?:\b(?:jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec|inc|corp|ltd|co|vs|mr|mrs|ms|dr|st|approx|est"
    r"|e\.g|i\.e|u\.s|u\.k)\.)$", re.I)


def sentences(text: str):
    for line in text.split("\n"):
        line = line.strip()
        if not line:
            continue
        out = []
        for s in (s.strip() for s in SENT_SPLIT.split(line) if s.strip()):
            if out and ABBREV_END.search(out[-1]):
                out[-1] = f"{out[-1]} {s}"
            else:
                out.append(s)
        yield from out


SUBJECT_STOPWORDS = {
    "the", "this", "that", "these", "in", "today", "since", "with", "after", "over", "our", "we", "last",
    "by", "as", "at", "from", "now", "annual", "annualized", "arr", "revenue", "q1", "q2", "q3", "q4",
    "a", "an", "and", "for", "of", "on", "to", "it", "its", "their", "they", "just", "how", "why",
    "what", "when", "new", "more", "than", "within", "across", "less", "nearly", "about", "less",
    "january", "february", "march", "april", "may", "june", "july", "august", "september",
    "october", "november", "december", "ai", "ceo", "cto", "cfo", "us", "u.s.", "series", "read",
    "learn", "see", "here", "there", "all", "every", "each", "one", "two", "three", "first",
    "before", "during", "while", "although", "following", "under", "between", "among", "almost",
    "within", "once", "then", "also", "both", "but", "if", "so", "yet",
}
CUSTOMER_PREFIX = re.compile(r"\bour (?:customers?|clients?|users?)\b|\b(?:customers?|clients?) (?:like|such as)\b", re.I)
CUSTOMER_URL = re.compile(r"/customers?/|/case-stud|/customer-stories/|/stories/", re.I)
SELF_PRONOUN = re.compile(r"\b(?:we|our|us)\b", re.I)
CAP_WORD = re.compile(r"\b[A-Z][A-Za-z0-9.&'-]*[A-Za-z0-9]\b")


def own_names(name: str, domain: str, aliases: str = ""):
    names = set()
    for d in [domain] + [a for a in (aliases or "").split(";") if a]:
        parts = (d or "").lower().split(".")
        stem = parts[1] if parts[0] in ("chat", "app", "www") and len(parts) > 2 else parts[0]
        if len(stem) >= 3:
            names.add(stem)
    raw = (name or "").lower()
    for part in [re.sub(r"\(.*?\)", "", raw)] + re.findall(r"\((.*?)\)", raw):  # "Z.ai (Zhipu AI)"
        n = re.sub(r"\b(inc|llc|ltd|corp|co|labs?|technologies|ai)\b\.?", "", part).strip(" ,.")
        if len(n) >= 3 and len(n.split()) <= 4:
            names.add(n)
    return names


def subject_of(sentence: str, first_pos: int, names: set, page_url: str = "") -> str:
    prefix = sentence[:first_pos]
    low_s, low_p = sentence.lower(), prefix.lower()
    has_own = lambda txt: any(re.search(rf"\b{re.escape(n)}\b", txt) for n in names)
    if CUSTOMER_PREFIX.search(prefix) or CUSTOMER_URL.search(page_url or ""):
        return "customer"
    named = [w for w in CAP_WORD.findall(prefix.replace("\u2019", "'"))
             if w.lower() not in SUBJECT_STOPWORDS and not w.isupper()]
    own = "|".join(re.escape(n) for n in names) or "(?!x)x"
    cue = re.compile(rf"\b(?:with|using|uses|use|on|chose|chooses) (?:{own})\b|powered by|built (?:on|with)"
                     r"|customer|case study|switched to|partner", re.I)
    first_other = bool(named) and not has_own(named[0].lower().split("'")[0])
    if SELF_PRONOUN.search(prefix) or has_own(low_p):
        return "customer" if first_other and cue.search(low_s) else "self"
    if named:  # another company is the subject
        return "customer" if cue.search(low_s) else "third_party"
    if has_own(low_s) or SELF_PRONOUN.search(sentence):
        return "self"
    return "unclear"


def _words(rx, text):
    return "; ".join(dict.fromkeys(m.group(0).strip() for m in rx.finditer(text))) or None


def _definition(sents):
    """Definition cue in the claim sentence or the next 3, in a sentence that is about ARR/run rate/revenue."""
    hits = []
    for t in sents:
        hits += [m.group(0) for m in DEF_MEANS.finditer(t)]
        if DEF_TOPIC.search(t):
            hits += [m.group(0) for m in DEFINITION.finditer(t)]
    return "; ".join(dict.fromkeys(h.strip() for h in hits)) or None


def find_claims(html: str, names: set = frozenset(), page_url: str = ""):
    out, seen = [], set()
    paras, quotes = paragraphs(html)
    sents, para_of = [], []
    for pi, p in enumerate(paras):
        for s in sentences(p):
            sents.append(s)
            para_of.append(pi)
    reposted = bool(PRESS_PAGE.search(" ".join(paras)))
    for i, s in enumerate(sents):
        matches = [(name, rx.search(s)) for name, rx in PATTERNS.items()]
        matches = [(n, m) for n, m in matches if m and (n not in NEEDS_MONEY or MONEY_OR_REVENUE.search(s))
                   and (n != "annualized" or REVENUE_WORD.search(s))]
        if not matches or s in seen:
            continue
        seen.add(s)
        first = min(m.start() for _, m in matches)
        around = " ".join(sents[max(0, i - 2):i + 4])
        para = paras[para_of[i]]
        definition = _definition(sents[i:i + 4])
        period = _words(PERIOD, around) or _words(TEXT_DATE, para)
        source = _words(SOURCE, around)
        subject = subject_of(s, first, names, page_url)
        press = None
        if subject == "self":
            press = _words(PRESS, s)
            if not press and any(s in q and PRESS.search(q) for q in quotes):
                press = "inside a <blockquote> that names an outlet or attribution"
            if not press and reposted:
                press = "page says it is a reposted article"
            if press:
                subject = "quoted_press"
        out.append({
            "raw_text": s[:600],
            "matched_pattern": ",".join(n for n, _ in matches),
            "amount_text": "; ".join(m.group(0).strip() for m in AMOUNT_RE.finditer(s)) or None,
            "has_definition": int(bool(definition)),
            "has_period": int(bool(period)),
            "has_source": int(bool(source)),
            "definition_words": definition, "period_words": period, "source_words": source,
            "press_words": press,
            "context": around[:1500],
            "subject": subject,
        })
    return out


def _parse(job):
    page_id, html_path, names, url = job
    try:
        return page_id, find_claims(read_html(html_path), names, url), None
    except Exception as e:  # reported, not fatal
        return page_id, None, f"{type(e).__name__}: {e}"


def extract_all(con, company_ids=None, workers=1, progress=None):
    """Parse every stored page (optionally only some companies). Returns (pages_parsed, parse_errors, claims).
    workers > 1 parses in separate processes (no network either way)."""
    rows = con.execute("""SELECT p.id, p.company_id, p.html_path, p.url, p.published_date,
                                 c.name AS cname, c.domain AS cdomain, c.aliases AS caliases
                          FROM pages p JOIN companies c ON c.id = p.company_id
                          WHERE p.html_path IS NOT NULL""").fetchall()
    if company_ids is not None:
        ids = set(company_ids)
        rows = [r for r in rows if r["company_id"] in ids]
    meta = {r["id"]: r for r in rows}
    jobs = [(r["id"], r["html_path"], own_names(r["cname"], r["cdomain"], r["caliases"]), r["url"]) for r in rows]
    if workers > 1:
        from concurrent.futures import ProcessPoolExecutor
        ex = ProcessPoolExecutor(max_workers=workers)
        results = ex.map(_parse, jobs, chunksize=20)
    else:
        ex, results = None, map(_parse, jobs)
    parsed = errors = total = 0
    for page_id, claims, err in results:
        r = meta[page_id]
        if err:
            errors += 1
            print(f"  parse error page {page_id}: {err}")
            continue
        parsed += 1
        con.execute("DELETE FROM claims WHERE page_id=?", (page_id,))
        for c in claims:
            con.execute(
                """INSERT INTO claims(company_id, page_id, raw_text, matched_pattern, amount_text, has_definition,
                   has_period, has_source, extracted_at, subject, published_date, context, definition_words,
                   period_words, source_words, press_words) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (r["company_id"], page_id, c["raw_text"], c["matched_pattern"], c["amount_text"],
                 c["has_definition"], c["has_period"], c["has_source"], now(), c["subject"], r["published_date"],
                 c["context"], c["definition_words"], c["period_words"], c["source_words"], c["press_words"]))
        total += len(claims)
        if progress and parsed % 500 == 0:
            progress(f"  extract: {parsed}/{len(jobs)} pages parsed, {total} claims so far")
    if ex:
        ex.shutdown()
    # claims of pages that no longer exist (pruned rows) are removed too
    con.execute("DELETE FROM claims WHERE page_id NOT IN (SELECT id FROM pages)")
    con.commit()
    return parsed, errors, total
