# Numbers verification (Phase 8)

Recomputed from `data/arr_audit.db` (companies, pages) and the reviewed claims (`data/exports/claims_reviewed_v5.csv`, same rows as v4), and checked against `final_stats_v5.json` (v4 plus the same-claim date rule).

| Number | My value | Expected | Result | Note |
|---|---|---|---|---|
| Final list | 961 | 961 | PASS |  |
| Denominator (ok) = 961 - dead - excluded | 939 = 961 - 11 - 11 | 939 (961 - 11 - 11) | PASS |  |
| Currency figure for own revenue | 28 of 939 (3.0%) | 28 of 939 (3.0%) | PASS |  |
| Date with a year in the claim sentence or paragraph | 10 of 28 (35.7%) | 11 of 28 | FAIL | Cognition's dates belong to a different claim ($73M Devin ARR), not the quoted $1.4B; same-claim rule gives 10 |
| Any period | 24 of 28 (85.7%) | 24 of 28 | PASS |  |
| Explains its own calculation | 1 of 28 (3.6%) | 1 of 28 | PASS | Higgsfield |
| Any definition line | 2 of 28 (7.1%) | 2 of 28 | PASS | Higgsfield, MarqVision |
| Cite an outside source | 0 of 28 (0.0%) | 0 of 28 | PASS |  |
| No period, no definition, no source | 4 of 28 (14.3%) | 4 of 28 | PASS | Gamma, Legora, Skild, throxy |
| ARR | 21 | 21 | PASS |  |
| Run rate | 7 | 7 | PASS |  |
| Annualized | 5 | 5 | PASS |  |
| Plain revenue | 0 | 0 | PASS |  |
| Run rate or annualized | 10 of 28 (35.7%) | 10 of 28 | PASS |  |
| Any own-revenue statement incl. growth-only | 34 of 939 (3.6%) | 34 of 939 | PASS |  |
| Human spot check | 18 of 20 | 18 of 20 | PASS |  |
| Company check | 28 of 28 | 28 of 28 | PASS |  |
| YC share of sample | 787 of 939 (83.8%) | 787 of 939 | PASS |  |
| Timeline secondary (not in the expected list) | 12 of 28 (42.9%) | - | - | follows the date count + AiSDR, Langdock |

PASS 17, FAIL 1.
