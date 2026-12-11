# ARR Audit

What AI company websites call revenue, and what they say about it.

We crawled the websites of 961 AI companies and read every sentence that states ARR, run rate or annualized revenue. Then we checked whether each figure has a date, a definition and a source.

## Headline findings

On the pages we crawled:

- **28 of 939** AI company websites (3.0%) state a figure for their own revenue in a currency.
- **10 of those 28** (35.7%) put a date with a year in the sentence or paragraph that states the figure.
- **1 of 28** explains how it calculates the figure.
- **0 of 28** cite an outside source, such as an audit or a filing.
- The 28 use **ARR** (21), **run rate** (7) and **annualized revenue** (5). Some use more than one.

One company (Gamma) shows its dollar sign as an icon beside the number; the markup, not the text, carries the currency. It is counted.

Charts and the full write-up are in [`report/final/`](report/final/).

## What this does not show

- Nothing about real revenue. We record what companies say, not whether it is true.
- Not that companies hide or inflate numbers. Most private companies do not publish revenue, and that is normal.
- No trends over time. There are too few companies, and page dates can be update dates.
- Only the companies' own websites. Press releases on news sites, investor decks, interviews and social media were not read.
- Not all AI companies. 84% of the sample (787 of 939) is YC companies with 5 or more people.

## How it works

```
4 public company lists (YC AI, Bessemer AI 100, Forbes AI 50, a16z Top 100)
        |  merge by domain, drop dead domains            -> 961 companies
        v
crawl through the ScrapeOps Proxy API
        |  homepage, linked about/pricing/blog/press pages, up to 15 posts
        |  basic request first; render_js or bypass only if basic fails
        v                                                -> 939 readable sites
extract
        |  sentences with ARR / run rate / annualized revenue; subject (self, customer, press)
        v
review
        |  LLM review of every claim; human spot check (18 of 20 agree)
        |  human check of every company with a figure (28 of 28 confirmed)
        v
strict date rule
        |  a date with a year, in the claim sentence or its paragraph, for the same figure
        v
exports
           data/exports/*.csv, *.json  ->  report/final/ (texts, charts, claims_public.csv)
```

## Quick start

```bash
git clone <repo-url> arr-audit
cd arr-audit
python -m venv .venv
.venv/Scripts/pip install -r requirements.txt   # macOS/Linux: .venv/bin/pip
cp .env.example .env                            # then put your key in SCRAPEOPS_API_KEY
```

**Check the numbers (no key, no network):**

```bash
python src/verify_numbers.py
python -m pytest -q tests
```

**Rebuild the report from the exports (no key):**

```bash
python -m src.run_phase8 charts     # report/final/charts/*.png
python -m src.run_phase8 package    # report/final/claims_public.csv and data copies
python -m src.build_texts           # report/final/headline_numbers.md, method_note.md, drafts.md
```

**Full run, phase by phase.** Crawl steps need the key and stop with a clear message without it. The later steps need the database that the crawl builds.

| Phase | Commands |
|---|---|
| 1. Company list | `python -m src.build_list`, `python -m src.merge_aliases` |
| 2. Test crawl | `python -m src.run_test [--n 10] [--retry-failed]` |
| 3. Crawl and extract | `python -m src.run_phase3 pilot`, `full`, `extract`, `export` |
| 4. Review and dates | `python -m src.run_phase4 unique`, `review`, `retry_excluded`, `wayback`, `yc_batches`, `stats` |
| 5. Spot check, unclear claims, claim types | `python -m src.phase5_judgments`, `python -m src.run_phase5 spot`, `unclear`, `wayback`, `stats` |
| 6. Strict date rule, Gamma | `python -m src.run_phase6 gamma`, `stats`, `check` |
| 7. Human company check | `python -m src.run_phase7 human`, `stats` |
| 8. Re-verification | `python -m src.run_phase8 reverify`, `stats`, `companies`, `verify`, `charts`, `package`, `bundle` |
| Texts | `python -m src.build_texts` |

A `Makefile` wraps these: `make setup`, `crawl`, `extract`, `review`, `report`, `verify`, `clean`.

## Credit cost

- Every request tries a plain basic request first. A paid option is used only when the basic request fails (an error, or a page with almost no visible text).
- `render_js=true` costs 10 credits a request. `bypass=generic_level_1` also costs 10. Check ScrapeOps' current pricing before a large run.
- `PAID_FETCH_CAP` in `.env` caps the total paid attempts (this run used 291 of 1,200). `CONCURRENCY` sets parallel requests (default 10).

## Data files

| File | What it is |
|---|---|
| `report/final/claims_public.csv` | One row per accepted own-revenue claim (64 rows, 34 companies), duplicates merged. |
| `report/final/headline_numbers.md` | The 5 numbers to publish, secondary numbers, what cannot be claimed. |
| `report/final/method_note.md` | Full method (same as `docs/METHOD.md`). |
| `report/final/drafts.md` | Draft posts with rounded wording. |
| `report/final/charts/` | 3 charts, no dates. |
| `report/final/numbers_verification.md` | Phase 8 check of every number. |
| `report/final/claims_reverified.csv` | The 28 quoted claims re-found in the stored pages. |
| `report/final/source_urls_v4.csv` | The page to link for each of the 28 companies. |
| `data/exports/final_stats_v5.json` | Final numbers. Source for every text and chart. |
| `data/exports/claims_reviewed_v5.csv` | Every reviewed claim with all judgments. |
| `data/exports/company_check_28_v5.csv` | The 28 companies with a figure, the quoted claim and the human check. |
| `data/exports/companies_v5.csv` | The 961 companies with final status (ok, dead, excluded). |

Every file in `data/exports/` is described in [`data/exports/README.md`](data/exports/README.md). Columns are in [`docs/DATA_DICTIONARY.md`](docs/DATA_DICTIONARY.md).

## Method

In short: four public lists, one crawl of each company's own site, a pattern-based extractor, an LLM review with two human checks, and a strict date rule. Full details are in [`docs/METHOD.md`](docs/METHOD.md).

## Limitations and reproducing

- Limits are listed in [`docs/LIMITATIONS.md`](docs/LIMITATIONS.md).
- `python src/verify_numbers.py` recomputes every headline number from `data/exports/` and prints PASS or FAIL.
- The crawled HTML and the working database are not in the repo (copyright and size). A new crawl will see changed websites.
- Changes between versions of the numbers are in [`CHANGELOG.md`](CHANGELOG.md).

## License

MIT. See [`LICENSE`](LICENSE). Quoted sentences in the data belong to the companies that published them.

Built with the [ScrapeOps Proxy API](https://scrapeops.io).
