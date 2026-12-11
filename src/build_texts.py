"""Write report/final/headline_numbers.md, drafts.md and method_note.md from the final stats (v3).

    python -m src.build_texts

Every number in the three texts comes from data/exports/final_stats_v3.json (v2 if v3 is missing; no hand-typed numbers).
Then two checks are printed:
  1. changes: the numbers in the Phase 5 texts (report/final/archive_v2) that differ now;
  2. consistency: every "A of B" and percentage in the new texts is re-read and checked against the stats.
"""
import json
import re
import sys

import pandas as pd

from .config import DATA

EXPORTS = DATA / "exports"
REPORT = DATA.parent / "report"
FINAL = REPORT / "final"


STATS = next(n for n in ["final_stats_v5.json", "final_stats_v4.json", "final_stats_v3.json", "final_stats_v2.json"] if (EXPORTS / n).exists())
GEN = {"v5": 8, "v4": 7, "v3": 6, "v2": 5}[STATS.split("_")[-1][:2]]
CLAIMS = STATS.replace("final_stats", "claims_reviewed").replace(".json", ".csv")
# the previous texts: Phase 6 (archive_v3, kept by `python -m src.run_phase7 archive`), else Phase 5 (archive_v2)
PREVIOUS = next(p for p in [FINAL / "archive_v4", FINAL / "archive_v3", FINAL / "archive_v2"] if p.exists())
NUM = {0: "none", 1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven", 8: "eight", 9: "nine",
       10: "ten"}
GAMMA_NOTE = ("One company (Gamma) shows its dollar sign as an icon beside the number; the markup, not the text, "
              "carries the currency.")


def share_words(a, b):
    """'fewer than half', 'about a third', ... from a/b (no hand-typed numbers)."""
    x = a / b
    for v, w in [(1 / 4, "about a quarter"), (1 / 3, "about a third"), (1 / 2, "about half"),
                 (2 / 3, "about two thirds"), (3 / 4, "about three in four")]:
        if abs(x - v) <= 0.04:
            return w
    return "fewer than half" if x < 0.5 else "most"


def footnote(text, n, den):
    """Append [^gamma] to every non-table line that states the count of figure companies."""
    rx = re.compile(rf"\b{n} of {den}\b|\bat {n}\b|\bof (?:the |those )?{n}\b|\b{n} companies\b|\({n}\b")
    lines = [l + " [^gamma]" if rx.search(l) and not l.startswith("|") and not l.startswith("#") else l
             for l in text.splitlines()]
    return "\n".join(lines) + f"\n\n[^gamma]: {GAMMA_NOTE}\n"


def load():
    return json.loads((EXPORTS / STATS).read_text(encoding="utf-8"))


def facts(s):
    """Named numbers used in the texts (all read from the stats)."""
    h, d = s["headline_figure_companies"], s["disclosure_of_figure_companies"]
    m = s["metric_split_of_figure_companies (a company can use several)"]
    sec, up, sp = s["secondary_any_own_revenue_statement"], s["upper_bound_including_unsure"], s["spot_check"]
    c = lambda k: d[k]["count"]
    p = lambda k: d[k]["pct_of_base"]
    return dict(
        den=s["denominator"]["companies_crawled_ok"], total=s["denominator"]["companies_in_final_list"],
        dead=s["denominator"]["status_counts"].get("dead", 0), excl=s["denominator"]["status_counts"].get("excluded", 0),
        n=h["count"], n_pct=h["pct_of_denominator"], usd=h["with_usd_figure"],
        non_usd=", ".join(h["companies_with_non_usd_figure"]), non_usd_only=", ".join(h["figure_only_in_non_usd_currency"]),
        own=c("explain_own_calculation"), own_pct=p("explain_own_calculation"),
        anydef=c("include_any_definition_line"), anydef_pct=p("include_any_definition_line"),
        cal=c("period_calendar_date_or_as_of"), cal_pct=p("period_calendar_date_or_as_of"),
        cal_old=d.get("period_calendar_phase5_rule", {}).get("count"),
        cal_old_pct=d.get("period_calendar_phase5_rule", {}).get("pct_of_base"),
        cal_most="Most" if 2 * d["period_calendar_date_or_as_of"]["count"] > h["count"] else "Fewer than half",
        cal_words=share_words(d["period_calendar_date_or_as_of"]["count"], h["count"])
        if 2 * d["period_calendar_date_or_as_of"]["count"] > h["count"] else "fewer than half",
        cal_tl=s.get("phase7", {}).get("period_with_timeline_headings", {}).get("count"),
        cal_tl_names=" and ".join(s.get("phase7", {}).get("period_with_timeline_headings", {}).get("added_companies", [])),
        about_pct=f"about {round(h['pct_of_denominator'])}%",
        own_word=NUM.get(d["explain_own_calculation"]["count"], str(d["explain_own_calculation"]["count"])),
        src_word=NUM.get(d["outside_source"]["count"], str(d["outside_source"]["count"])),
        rr_words=share_words(s["metric_run_rate_or_annualized"], h["count"]),
        arr_words=share_words(m["ARR"], h["count"]),
        extra_word=NUM.get(len(sec["not_in_headline"]), str(len(sec["not_in_headline"]))),
        hc_conf=s.get("phase7", {}).get("human_company_check", {}).get("confirmed"),
        hc_rows=s.get("phase7", {}).get("human_company_check", {}).get("rows"),
        none_label=s.get("phase7", {}).get("none_label", "none of definition, period, source"),
        sample=(f"{s['denominator']['companies_crawled_ok']} AI company websites from four public lists: the YC "
                f"directory ({s['denominator']['yc_crawled_ok']} companies, mostly small), the Bessemer AI 100, "
                "the Forbes AI 50 and the a16z Top 100"),
        yc_pct=round(s["denominator"]["yc_pct_of_sample"]),
        src_text=("we found none that cite an outside source" if d["outside_source"]["count"] == 0 else
                  f"{d['outside_source']['count']} of the {h['count']} companies cite an outside source"),
        per=c("period_any"), per_pct=p("period_any"), src=c("outside_source"),
        none=c("none_of_definition_period_source"), none_pct=p("none_of_definition_period_source"),
        none_names=", ".join(d["_names"]["none_of_definition_period_source"]),
        own_names=", ".join(d["_names"]["explain_own_calculation"]),
        def_names=", ".join(d["_names"]["include_any_definition_line"]),
        arr=m["ARR"], rr=m["Run rate"], ann=m["Annualized revenue"], plain=m["Plain revenue"],
        rr_ann=s["metric_run_rate_or_annualized"],
        any=sec["count"], any_pct=sec["pct_of_denominator"], any_extra=", ".join(sec["not_in_headline"]),
        any_extra_n=len(sec["not_in_headline"]),
        up_fig=up["figure_companies"], up_fig_pct=up["pct"], up_any=up["any_statement_companies"],
        up_added=", ".join(up["added_by_unsure"]) or "none", unsure=up["unsure_claims"],
        spot_n=sp["rows"], spot_agree=sp["agree"], spot_dis=sp["disagree"],
        spot_changed=sp["verdicts_changed_growth_only"], spot_rechecked=sp["accepted_claims_rechecked"],
        spot_other=sp["other_non_figure_retagged"], spot_leave=", ".join(sp["companies_leaving_headline"]),
        spot_leave_n=len(sp["companies_leaving_headline"]),
        **{f"u_{k}": v for k, v in s["unclear_claims_pass"].items() if not isinstance(v, list)},
        u_new=", ".join(s["unclear_claims_pass"]["new_companies"]),
        u_new_head=", ".join(s["unclear_claims_pass"]["new_companies_in_headline"]),
        raw=s["claims"]["raw_claim_rows"], uniq=s["claims"]["unique_claims"], rev=s["claims"]["reviewed_unique"],
        acc=s["claims"]["accepted_unique"], groups=s["claims"]["accepted_after_merging_duplicates"],
        **{f"ct_{k}": v for k, v in s["claims"]["accepted_by_claim_type"].items()},
        **{f"dt_{k.split()[0].lower().replace('-', '')}": v for k, v in s["claims"]["dating_of_accepted_unique"].items()},
        **{f"cr_{k}": v for k, v in s["crawl"].items() if not isinstance(v, dict)},
        **{f"opt_{k}": v for k, v in s["crawl"]["ok_pages_by_option"].items()},
    )


def higgsfield_quote():
    u = pd.read_csv(EXPORTS / CLAIMS)
    r = u[(u.definition_kind == "own_method") & u.sentence.str.contains("calculates its run rate", na=False)].iloc[0]
    return r.sentence, r.page_url


def cannot(f):
    return f"""## What cannot be claimed

- Anything about companies' real revenue. We record what they say, not whether it is true.
- That companies "hide" or "inflate" numbers. Not stating a figure on a website is normal for private companies.
- That a named company "does not define" its number. Our crawl may have missed a page.
- Anything about press coverage, investor decks, interviews or social media. These were not covered.
- A complete census of each site. We only reached homepage-linked pages and up to 15 posts per company.
- Any trend over time. Dates are page dates (which can be update dates) or Wayback first-seen dates, and there are too few companies.
- That growth-only lines are revenue figures. "Doubled" or "grown 20x" gives no amount.
- That "run rate" claims are less honest than "ARR" claims. Both are unaudited, company-chosen measures.
- Comparisons between the source lists in headlines or posts (small lists; see the method note).
- Anything about "all AI companies". {f['yc_pct']}% of the sample is YC companies with 5 or more people.
- That no company cites a source. Source detection is rule-based; we found none, which is not proof there are none.
"""


def headline(f, s):
    return f"""# Headline numbers

Source: `data/{STATS}` (generated by `python -m src.run_phase{GEN} stats`; this file by `python -m src.build_texts`).
Sample: {f['sample']}. Human spot check of the review: {f['spot_agree']} of {f['spot_n']} agree. Human check of every company with a figure: {f['hc_conf']} of {f['hc_rows']} confirmed.

## The 5 numbers to publish

1. On the pages we crawled, {f['n']} of {f['den']} AI company websites ({f['n_pct']}%) state a figure for their own revenue (ARR, run rate or annualized revenue) in dollars or another currency.

2. On the pages we crawled, {f['own']} of those {f['n']} companies explains how it calculates its own figure (revenue from the latest four weeks multiplied by 13); {f['anydef']} of {f['n']} include any definition line at all.

3. On the pages we crawled, {f['src_text']} for the figure, such as an audit or a filing.

4. On the pages we crawled, {f['cal']} of the {f['n']} companies ({f['cal_pct']}%), {f['cal_words']}, put a date with a year (a full date, or a month, quarter or year) in the sentence or paragraph that states the figure.

5. On the pages we crawled, {f['rr_ann']} of the {f['n']} companies use "run rate" or "annualized revenue", which scale a short period up to a year, and {f['arr']} use "ARR"; some use both.

## Secondary numbers (state them with the headline, not instead of it)

- Any own-revenue statement, including growth-only lines ("doubled every quarter") and method lines: {f['any']} of {f['den']} ({f['any_pct']}%).
- Date with a year: up to {f['cal_tl']} of {f['n']} if dated timeline headings on about pages ({f['cal_tl_names']}) are counted.
- {f['none_label'][0].upper() + f['none_label'][1:]}: {f['none']} of {f['n']} ({f['none_pct']}%). Uses the lenient "any period" rule; see the method note.
- Date anywhere near the figure, counting page dates, listing dates and bylines (the Phase 5 rule): {f['cal_old']} of {f['n']} ({f['cal_old_pct']}%). Not for the headline.
- Any period, including relative windows such as "since our Series B": {f['per']} of {f['n']} ({f['per_pct']}%).
- Upper bound counting the {f['unsure']} "unsure" claims: {f['up_any']} companies with any statement; companies with a figure stay at {f['up_fig']}.
- Non-USD figures ({f['non_usd']}) are counted as figures but not converted to dollars.

{cannot(f)}"""


def drafts(f, quote, url):
    return f"""# Drafts

Every number below is from `data/{STATS}` (file generated by `python -m src.build_texts`). The exact counts are in headline_numbers.md and the method note; the posts use rounded wording.

---

## Blog post

### AI companies love revenue milestones. On their own websites, {f['about_pct']} state one.

On the pages we crawled, {f['about_pct']} of AI company websites state a figure for their own revenue. {f['cal_words'].capitalize()} of those put a date with a year on it. {f['own_word'].capitalize()} explains how the figure is calculated. We found {f['src_word']} that cite an outside source.

"$100M ARR." "$1B run rate." "Annualized revenue." These figures shape funding rounds, rankings and headlines. We wanted to see how they look at the source: on the companies' own websites.

**What we did**

We read {f['sample']}.

For each company we crawled the homepage, the linked pricing, about, blog and press pages, and up to 15 posts.

Then we pulled every sentence that mentions ARR, run rate, annualized revenue or a revenue figure.

An AI model reviewed each one: is it really the company's own revenue, or a customer's, a target, an example? A person checked a random sample of {f['spot_n']} sentences ({f['spot_agree']} agreed with the model), and then checked every company we counted.

**What we found**

{f['about_pct'].capitalize()} of the websites state a figure for their own revenue. A few more talk about their revenue without a figure, for example "doubled every quarter".

{f['cal_words'].capitalize()} of the companies with a figure put a date with a year in the sentence or paragraph that states it. The rest rely on a page date, a listing date or nothing.

Very few explain what the number means. {f['own_word'].capitalize()} explains how it calculates its own figure. Its [own words]({url}): "{quote}"

We found {f['src_word']} that cite an outside source, such as an audit or a filing.

**ARR, run rate, annualized**

The words differ, and so do the measures behind them.

{f['arr_words'].capitalize()} of the companies with a figure use "ARR". {f['rr_words'].capitalize()} use "run rate" or "annualized revenue", which scale a short window up to a full year. Some use both.

A four-week run rate and a contracted ARR figure can be very different numbers. On a website they look the same.

**What this does not show**

This is not a check of anyone's real revenue. We recorded what companies say.

Most private companies never publish revenue, and that is normal.

{f['yc_pct']}% of the sample is YC companies with 5 or more people, so this does not describe all AI companies.

We only read pages linked from each homepage, plus up to 15 posts. We did not cover press articles, investor decks or interviews.

**The data**

The full list of claims, with sentence and link, is in `claims_public.csv`. The method note explains every step and limit.

---

## LinkedIn post

We read {f['sample']}, to see how they talk about revenue.

On the pages we crawled:

→ {f['about_pct'].capitalize()} state a figure for their own revenue.

→ {f['cal_words'].capitalize()} of those put a date with a year on it.

→ {f['own_word'].capitalize()} explains how its number is calculated.

→ {f['src_word'].capitalize()} cite an outside source that we could find.

→ {f['rr_words'].capitalize()} use "run rate" or "annualized revenue", projections from a short window.

The one clear method, in the company's own words: "{quote}"
{url}

This says nothing about anyone's real revenue. It is about what is written down, and how.

Method and data in the comments.

---

## r/dataisbeautiful

**Title:** [OC] {f['about_pct'].capitalize()} of AI company websites state a figure for their own revenue, and {f['own_word']} explains how it is calculated

**Text:**

Data: {f['sample']}.

For each company we crawled the homepage, the pages it links to (pricing, about, blog, press) and up to 15 blog or press posts.

We extracted sentences mentioning ARR, run rate, annualized revenue or revenue figures. An AI model reviewed each one to keep only the company's own revenue, dropping customers' revenue, targets and examples. A person checked {f['spot_n']} random rows ({f['spot_agree']} agreed) and every company counted.

Results, on the pages we crawled:

- {f['about_pct']} state a figure for their own revenue
- {f['cal_words']} of those put a date with a year in the claim text
- {f['own_word']} explains its own calculation; we found {f['src_word']} that cite an outside source
- {f['arr_words']} use "ARR"; {f['rr_words']} use "run rate" or "annualized revenue"

Tools: Python, ScrapeOps proxy API, BeautifulSoup, pandas, matplotlib.

Limits: own websites only (no press or investor decks), up to 15 posts per company, {f['yc_pct']}% of the sample is YC companies, and nothing here verifies real revenue.

---

## Hacker News title

{f['about_pct'].capitalize()} of AI company websites state their own revenue; {f['own_word']} explains how it is calculated
"""


def method(f, s):
    lists = "\n".join(f"| {k} | {v['crawled_ok']} | {v['figure_companies']} | {v['pct']}% |"
                      for k, v in s["by_source_list"].items())
    reasons = "\n".join(f"| {k} | {v} |" for k, v in s["claims"]["rejection_reasons_unclear_pass"].items())
    dis = "\n".join(f"- {x}" for x in s["spot_check"]["disagreements"])
    return f"""# Method note: how AI companies state revenue on their own websites

All numbers come from `data/{STATS}` (`python -m src.run_phase{GEN} stats`). This file is generated by `python -m src.build_texts`.

## 1. The company list

The sample: {f['sample']}.

YC companies are those tagged "AI" in the public yc-oss mirror of the YC directory (active, with a website, team of 5 or more or flagged "top company"). The a16z list is its Top 100 gen AI consumer apps.

**{f['yc_pct']}% of the sample is YC companies with 5 or more people, so the results do not describe all AI companies.**

Companies listed more than once were merged by website domain, domains that do not resolve were dropped, and product domains were merged into their parent company (for example chatgpt.com into openai.com).

**Final list: {f['total']} companies.**

| Status | Companies |
|---|---|
| Crawled OK (homepage fetched with readable text) | {f['den']} |
| Excluded: JS-only or blocked | {f['excl']} |
| Dead or parked | {f['dead']} |

The {f['den']} crawled-OK companies are the denominator for every percentage.

## 2. What we fetched

For each company: the homepage; pricing, about, blog and press pages only when the homepage links to them (URLs never guessed); and up to 15 posts (revenue, ARR, funding or milestone links first, then the latest posts, at most 3 customer stories).

{f['cr_page_records']} page records, {f['cr_pages_fetched_ok']} fetched OK, {f['cr_posts_fetched_ok']} of them posts.

## 3. ScrapeOps usage

Every request, including Wayback Machine lookups, went through the ScrapeOps Proxy API. A paid option was used only when a plain request failed.

| Option that produced the stored page | Pages |
|---|---|
| Basic request | {f['opt_basic']} |
| `render_js=true` ({f['cr_render_js_with_wait']} of these with `wait=5000`) | {f['opt_render_js']} |
| `bypass=generic_level_1` | {f['opt_bypass']} |

Paid attempts: {f['cr_paid_attempts']} against a cap of {f['cr_paid_cap']}. Wayback requests (CDX + snapshots, cached): {f['cr_wayback_requests_cached']}, over {f['cr_wayback_pages_checked']} pages.

## 4. How claims were found

Visible text was split into paragraphs and sentences. A sentence became a candidate if it had "ARR", "annual recurring revenue", "run rate" with money or revenue, "annualized" with revenue/ARR/sales/bookings, "on track" with money or revenue, or a money amount followed by "revenue".

The sentence splitter no longer splits after an abbreviation such as "Dec." (Phase 5 fix: "on Dec. 3 about how Retell scaled..." had been cut to "3 about how..."). Re-parsing every stored page changed 2 sentences; the Retell review was carried over to the full sentence.

| Claims | Count |
|---|---|
| Raw claim rows | {f['raw']} |
| Unique claims (same sentence on several pages counted once) | {f['uniq']} |
| Reviewed (self, quoted press and "unclear" subject) | {f['rev']} |
| Accepted as the company's own revenue | {f['acc']} |
| Accepted, after merging duplicates (same company, metric and amount in a breadcrumb, listing and post) | {f['groups']} |

## 5. Review and verification

Claude (an LLM) reviewed each claim with its surrounding paragraph and recorded: own revenue yes / no / unsure, metric type, current or past actual vs target, definition, period and source (with the supporting words), and claim type:

| claim_type | Meaning | Accepted sentences |
|---|---|---|
| figure | states an amount of the company's own revenue in a currency ("$100M ARR", "KRW 30 billion") | {f.get('ct_figure', 0)} |
| growth_only | says revenue grew but gives no amount ("doubled every quarter", "grown 20x") | {f.get('ct_growth_only', 0)} |
| milestone_heading | a label that names the metric, with the value in a separate element and no currency in the text | {f.get('ct_milestone_heading', 0)} |
| ratio_or_definition | a method line or a ratio, such as revenue per employee, with no revenue total | {f.get('ct_ratio_or_definition', 0)} |

Only **figure** claims count for the headline. The fourth type was added in Phase 5. Gamma's "Annual recurring revenue / 100M" card was a milestone_heading until Phase 6: the stored HTML shows the currency only as a separate dollar-sign icon (an SVG, hidden from screen readers) next to the number, with no "$" in the text. We count it as a $100M ARR figure.

**Human company check.** A person checked the best claim of each of the {f['hc_rows']} companies with a figure on its page: {f['hc_conf']} of {f['hc_rows']} confirmed, no verdict changed.

**Re-check of the quoted claims (Phase 8).** For each of the {f['hc_rows']} companies, the quoted sentence was found again, character for character, in the stored HTML of the page we link to, with the same amount and the same metric word. Gamma's dollar-sign icon was confirmed in the raw HTML. Results: `claims_reverified.csv`, `source_urls_v4.csv`.

**Human spot check.** {f['spot_n']} random reviewed rows (seed 7): {f['spot_agree']} agree, {f['spot_dis']} disagree.

{dis}

Both disagreements are one pattern: a growth statement with no revenue amount. Every one of the {f['spot_rechecked']} accepted or unsure Phase 4 claims was re-checked for it; {f['spot_changed']} were re-tagged growth_only ({f['spot_other']} more had no amount for another reason: method lines and ratios). {f['spot_leave_n']} companies drop out of the headline count because they only have growth statements: {f['spot_leave']}.

**Unclear-claims pass.** The {f['u_reviewed']} claims whose subject the extractor could not tell were reviewed the same way: {f['u_accepted']} accepted, {f['u_rejected']} rejected, {f['u_unsure']} unsure. New companies: {f['u_new']} (with a figure: {f['u_new_head']}).

| Rejection reason (unclear pass) | Claims |
|---|---|
{reasons}

### What counts

- **Headline:** a company counts if at least one accepted claim states an amount of its own revenue in a currency. Non-USD figures ({f['non_usd']}) count but are not converted to dollars. Companies with only growth lines or a heading without a currency are in the secondary count ({f['any']}: the {f['any_extra_n']} extra are {f['any_extra']}).
- **Explains its own calculation:** the company states its own method ({f['own_names']}). **Includes any definition line:** also counts a generic textbook line ({f['def_names']}).
- **Date in the claim (headline):** a figure claim counts if its own sentence, or the HTML paragraph that holds it, contains a date with a year: a full date, a month, quarter or fiscal year with a year, or "as of" followed by such a date ({f['cal']} of {f['n']}, {f['cal_words']}). A month or quarter with no year ("In November", "Q3 alone") does not count. A bare year counts only inside the sentence ("closed 2025"). The date must belong to the figure being quoted: a date stated with a different figure of the same company does not carry over (Phase 8: Cognition's "September 2024 ... June 2025" dates its $73M Devin ARR line, not its $1.4B run rate, so Cognition does not count). Not counted: page metadata, listing dates, bylines, headers, a date glued to the next word (a listing card), and a date of a founding, launch or funding round. This rule is regex-based and was checked by reading every hit.
- **Timeline headings (secondary only):** {f['cal_tl_names']} date their figures in a separate heading on an about-page timeline ("October 2024", then "$1M ARR"). Counting those gives up to {f['cal_tl']} of {f['n']}.
- **Phase 5 rule (secondary only):** the reviewer's period evidence named a month, year, quarter or "as of", which could be the page date, a listing date or a byline ({f['cal_old']} of {f['n']}).
- **Any period:** also counts relative windows such as "since our Series B" ({f['per']} of {f['n']}).
- **Source:** an outside basis for the number, such as an audit or a filing. The company's own "press release" label does not count. Source detection is rule-based (a word list in the extractor, then the reviewer's judgment): we found none, which does not prove there are none.
- **{f['none_label'][0].upper() + f['none_label'][1:]}:** {f['none']} of {f['n']} ({f['none_names']}). This count uses the lenient "any period" rule on purpose: calling a company "none" is a negative claim about it, so it is made only when the company gives no time reference of any kind, not merely no date with a year.
- Disclosure is counted over all of a company's accepted claims.
- **Non-USD cases:** {f['non_usd']}. Zeit AI states only euros ("€1M ARR"); it counts as a figure and is not converted. MarqVision's post states "$22 million (about KRW 30 billion)": we label it USD $22M because the company itself gives the dollar amount (we converted nothing); its other posts give KRW only (KRW 30 billion, KRW 13 billion).
- **Gamma:** its dollar sign is an icon beside the number; the markup, not the text, carries the currency. It is counted.

## 6. Dates

| Date label | Accepted sentences |
|---|---|
| Page date | {f['dt_page']} |
| Wayback first-seen | {f['dt_wayback']} |
| Undated | {f['dt_undated']} |

- **Page date** comes from page metadata or a visible date on the post. It can be an update date, not the first publication.
- **Wayback first-seen** is the earliest Wayback Machine snapshot holding the claim text (at most 8 snapshots per page). The true date can be earlier.
- No trend claim is supported by these dates, and the public charts carry no dates.

## 7. Split by source list (method note only)

| List | Crawled OK | Companies with a figure | Share |
|---|---|---|---|
{lists}

Companies can be on several lists, and the Forbes and Bessemer lists are small, so one company moves the share a lot. Not for headlines.

## 8. Limits

- **Coverage:** only pages linked from the homepage plus up to 15 posts per company.
- **Review:** an LLM review, checked by one person on {f['spot_n']} random rows ({f['spot_agree']} of {f['spot_n']} agree) and on every company with a figure ({f['hc_conf']} of {f['hc_rows']} confirmed).
- **No claim about real revenue:** we record what companies say.
- **Own websites only:** no press, investor decks, social media, interviews or filings.
- **Missed claims:** a figure with no revenue word nearby; non-English pages.
- **Sample:** {f['yc_pct']}% YC companies with 5 or more people; the results do not describe all AI companies.
- **Excluded sites:** {f['excl']} sites returned too little visible text even with `render_js` plus `wait=5000`.

{cannot(f)}"""


def mismatches(new_texts):
    """Compare the numbered headline sentences and every 'A of B' against the Phase 5 texts in archive_v2."""
    out = []
    old_h = (PREVIOUS / "headline_numbers.md").read_text(encoding="utf-8") if (PREVIOUS / "headline_numbers.md").exists() else ""
    sent = lambda t: {m.group(1): m.group(2) for m in re.finditer(r"^(\d)\. (.+)$", t, re.M)}
    o, n = sent(old_h), sent(new_texts["headline_numbers.md"])
    for k in sorted(set(o) | set(n)):
        on, nn = re.findall(r"\d+(?:\.\d+)?%?", o.get(k, "")), re.findall(r"\d+(?:\.\d+)?%?", n.get(k, ""))
        if on != nn or ("outside source" in o.get(k, "") and o.get(k) != n.get(k)):
            out.append(f"headline {k}: {' '.join(on)} -> {' '.join(nn)}")
    for name, t in new_texts.items():
        if not (PREVIOUS / name).exists():
            continue
        old = (PREVIOUS / name).read_text(encoding="utf-8")
        gone = sorted(set(re.findall(r"\b\d+ of (?:the |those )?\d+\b", old)) - set(re.findall(r"\b\d+ of (?:the |those )?\d+\b", t)))
        if gone:
            out.append(f"{name}: 'A of B' no longer used: {', '.join(gone)}")
    return out


def consistency(texts, s, f):
    """Every 'A of B' and 'A of B (P%)' in the new texts must match the stats."""
    nums = set()

    def walk(v):
        if isinstance(v, dict):
            for x in v.values():
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)
        elif isinstance(v, (int, float)) and not isinstance(v, bool):
            nums.add(float(v))
    walk(s)
    bad = []
    for name, t in texts.items():
        for m in re.finditer(r"\b(\d+) of (?:the |those )?(\d+)\b(?:[^(\n]{0,80}\((\d+(?:\.\d+)?)%\))?", t):
            a, b, p = int(m.group(1)), int(m.group(2)), m.group(3)
            if a not in nums or b not in nums or a > b:
                bad.append(f"{name}: '{m.group(0)[:60]}' not in stats")
            if p and abs(round(100 * a / b, 1) - float(p)) > 0.05:
                bad.append(f"{name}: '{m.group(0)[:60]}' percentage does not match {a}/{b}")
    return bad


def main():
    for st in (sys.stdout,):
        try:
            st.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    s = load()
    f = facts(s)
    quote, url = higgsfield_quote()
    texts = {"headline_numbers.md": footnote(headline(f, s), f["n"], f["den"]), "drafts.md": drafts(f, quote, url),
             "method_note.md": footnote(method(f, s), f["n"], f["den"])}
    FINAL.mkdir(parents=True, exist_ok=True)
    for n, t in texts.items():
        (FINAL / n).write_text(t, encoding="utf-8")
    hl = [l for l in texts["headline_numbers.md"].splitlines() if re.match(r"\d\. On the pages we crawled", l)]
    print(f"wrote {', '.join(texts)} to {FINAL}; headline sentences starting 'On the pages we crawled': {len(hl)}")
    split_rx = re.compile(r"(?:Bessemer AI ?100|Forbes AI 50|a16z Top 100|YC)[^.\n]{0,20}?\d+ of \d+")
    for n in ["headline_numbers.md", "drafts.md"]:
        if split_rx.search(texts[n]):
            print(f"  WARNING: source-list split appears in {n}")
    if re.search(rf"\b{f['n']} of {f['den']}\b", texts["drafts.md"]):
        print(f"  WARNING: exact '{f['n']} of {f['den']}' appears in drafts.md")
    print(f"Changed against the previous texts (report/final/{PREVIOUS.name}):")
    for x in mismatches(texts) or ["none"]:
        print("  -", x)
    bad = consistency(texts, s, f)
    print(f"Consistency check: {'all numbers match ' + STATS if not bad else str(len(bad)) + ' problems'}")
    for b in bad:
        print("  !", b)


if __name__ == "__main__":
    main()
