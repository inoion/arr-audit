# Changelog

Numbers are versioned. Earlier export files are kept, never overwritten (`final_stats_v2` ... `final_stats_v5`).

## Phase 9: repo prep
- README, docs (METHOD, DATA_DICTIONARY, LIMITATIONS), LICENSE (MIT), Makefile, pinned requirements.
- `src/verify_numbers.py`: recomputes every headline number from the exports, with no network and no key.
- Tests in `tests/` (date rule, subject tagging, definition false positive, claim types, `.env.example`).
- `data/exports/companies_v5.csv`: the final list with final status (the old `companies.csv` is a Phase 3 export).
- Fixed the amount label for figures under $10M in `claims_public.csv`: AiSDR `$0M` -> `$500K`, throxy `$2M` -> `$1.5M`.
- `src.build_list` now stops with a clear message when the key is missing.

## Phase 8: re-verification (v5)
- All 28 quoted claims re-found in the stored HTML: sentence, amount and metric word match.
- Same-claim date rule: a date counts only for the figure it is stated with.
- **Date with a year: 11 -> 10 of 28 (35.7%).** Cognition drops out: "September 2024 ... June 2025" dates its $73M Devin ARR line, not its $1.4B run rate.
- Timeline secondary line: 13 -> 12 of 28.
- MarqVision labelled USD $22M as the company states it ("$22 million (about KRW 30 billion)").

## Phase 7: human company check (v4)
- A person checked the quoted claim of all 28 companies with a figure: 28 of 28 confirmed.
- Date rule needs a year: a month or quarter with no year no longer counts.
- **Date with a year: 12 -> 11 of 28.** Aside drops out ("In November").
- Gamma footnote; `currency_source` column (text / icon) in `claims_public.csv`.

## Phase 6: strict date rule and Gamma (v3)
- Strict date rule: only the claim sentence or its own paragraph; page metadata, listing dates and bylines do not count.
- **Date in the claim: 23 (Phase 5 rule) -> 12 of 28.**
- Gamma counted as a $100M ARR figure (dollar-sign icon in the markup). **Figure companies: 27 -> 28 of 939.**

## Phase 5: spot check and claim types (v2)
- Human spot check of 20 reviewed rows: 18 agree. Both disagreements were growth-only lines, so every accepted claim was re-checked for that pattern.
- `claim_type` (figure, growth_only, milestone_heading, ratio_or_definition); only figures count for the headline.
- Review of the 89 claims with an unclear subject: 26 accepted.
- Duplicate claims merged. Headline: 27 of 939; any own-revenue statement: 34 of 939.

## Phase 4: review, dates, first stats
- Duplicate sentences removed; LLM review of every own-company claim.
- One `render_js` + `wait` retry for JS-only homepages.
- Wayback first-seen dates for undated claims; YC batch per company; first `final_stats.json`.

## Phase 3: pilot and full crawl
- Seeded pilot of 50 companies, then the full crawl in batches of 100, with an adaptive concurrency limiter.
- Raw HTML stored gzipped; extraction re-runs on stored pages without the network.

## Phase 2: test crawl
- Crawl and extraction tested on 10 companies; retry of failed pages.

## Phase 1: company list
- Four public lists merged by domain, product domains merged into the parent company, dead domains dropped: 961 companies.
