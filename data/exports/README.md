# data/exports

Small CSV and JSON exports. The final numbers are in the `_v5` files. Older versions are kept so every change can be traced (see `CHANGELOG.md`). Columns of the main files are in `docs/DATA_DICTIONARY.md`.

## Final (v5, Phase 8)

| File | What it is |
|---|---|
| `final_stats_v5.json` / `.csv` | Final numbers. Every text, chart and `src/verify_numbers.py` use this. |
| `claims_reviewed_v5.csv` | Every reviewed claim (219 rows) with all judgments: own revenue yes/no, claim_type, metric, amount, currency, definition, period and source with evidence, strict date words, dates. |
| `company_check_28_v5.csv` | The 28 companies with a figure: the quoted claim, its page, the human check and the final date verdict. |
| `companies_v5.csv` | The 961 companies in the final list, with their source lists and final status (939 ok, 11 dead, 11 excluded). |

## Human checks

| File | What it is |
|---|---|
| `spot_check_20.csv` | 20 random reviewed claims with a person's verdict (18 agree). |
| `company_check_28.csv` | The 28-company check as filled in by hand (Phase 6 date column). |
| `unclear_reviewed.csv` | Review of the 89 claims whose subject the extractor could not tell. |

## Earlier versions (kept for comparison)

| File | Phase | Note |
|---|---|---|
| `final_stats_v4.json` / `.csv`, `claims_reviewed_v4.csv`, `period_strict_v4.csv`, `company_check_28_v4.csv` | 7 | Date with a year: 11 of 28. |
| `final_stats_v3.json` / `.csv`, `claims_reviewed_v3.csv`, `period_strict_v3.csv` | 6 | Strict date rule, month without a year still counted: 12 of 28. |
| `final_stats_v2.json` / `.csv`, `claims_reviewed_v2.csv` | 5 | Before the Gamma decision: 27 figure companies. |
| `final_stats.json` / `.csv`, `self_claims_reviewed.csv` | 4 | First reviewed numbers. |
| `claims_unique.csv` | 4 | Unique claim sentences sent to review. |
| `claims.csv`, `companies.csv`, `stats.json`, `top_self_claims_by_amount.csv` | 3 | Raw extractor output after the full crawl. `companies.csv` has the Phase 3 status (936 ok, 25 dead), not the final one. |
| `phase3/` | 3 | The same Phase 3 exports from before the Phase 4 re-extraction. |
