# Data dictionary

## report/final/claims_public.csv

One row per accepted own-revenue claim. Copies of the same claim (same company, metric and amount, for example a blog listing, a breadcrumb and the post itself) are merged into one row. 64 rows, 34 companies.

| Column | Meaning |
|---|---|
| `company` | Company name. |
| `domain` | Company website domain. |
| `claim_type` | `figure`: states an amount of the company's own revenue in a currency. `growth_only`: says revenue grew, with no amount. `milestone_heading`: names the metric, with the value in a separate element and no currency. `ratio_or_definition`: a method line or a ratio, with no revenue total. Only `figure` counts for the headline. |
| `metric_type` | The word the company uses: `ARR`, `run_rate`, `annualized_revenue` or `revenue`. |
| `stated_amount` | The amount in US dollars as stated (`$100M`, `$1.5B`, `$500K`). Empty when the figure is not in dollars. |
| `currency` | `USD`, `EUR` or `KRW`. Empty for claims with no amount. |
| `currency_source` | `text`: the currency is in the text. `icon`: the currency is only an icon beside the number (Gamma). Empty for claims with no amount. |
| `sentence` | The claim sentence as it appears on the page. Long sentences are cut with `...`. |
| `page_url` | The page where the claim was found. |
| `other_pages` | Other pages with the same claim, separated by `;`. |
| `copies_merged` | How many pages held this claim. |
| `explains_own_calculation` | `yes` if the company states its own method (for example "revenue from the latest four weeks multiplied by 13"). |
| `includes_definition_line` | `yes` if there is any definition line, including a generic one. |
| `period_in_claim_text` | `yes` if the claim sentence or its own paragraph has a date with a year (strict rule; see docs/METHOD.md). |
| `period_any` | `yes` if there is any time reference, including relative ones ("since our Series B") or a page date. |
| `outside_source` | `yes` if the figure cites an outside basis such as an audit or a filing. None found. |
| `date` | Page date or Wayback first-seen date (YYYY-MM-DD). Empty if undated. |
| `date_label` | `page date`, `Wayback first-seen` or `undated`. A page date can be an update date. |

## data/exports/company_check_28_v5.csv

One row per company with a revenue figure (28 rows), with the claim we quote for it.

| Column | Meaning |
|---|---|
| `company` | Company name. |
| `domain` | Company website domain. |
| `best_claim_sentence` | The claim sentence we quote for the company, exactly as stored. |
| `page_url` | The page to link to. The sentence was re-found on this page (see `report/final/source_urls_v4.csv`). |
| `metric_type` | `ARR`, `run_rate` or `annualized_revenue`. |
| `amount_text` | The amount as a short label (`$100M`, `EUR 1,000,000`). |
| `currency` | `USD` or `EUR`. MarqVision is `USD` because its post states "$22 million (about KRW 30 billion)". |
| `period_from` | Phase 6 note on where a date was seen: `Wayback first-seen: <date>`, a page date, or `text: <words>`. Kept as written in Phase 6, so it can name words that no longer count (a month with no year). Use `counts_for_date_in_text` for the final verdict. |
| `counts_for_date_in_text` | `yes: <date words>` if the quoted claim (or a copy of the same figure) has a date with a year in its sentence or paragraph; otherwise `no`. v5 sets Cognition to `no`: its dated sentence is about a different figure. |
| `added_in_unclear_pass` | `yes` if the company was added by the Phase 5 review of claims whose subject was unclear; Gamma's value says it counts as a figure only from Phase 6. |
| `human_check` | A person's verdict after opening the page. Starts with `yes` (confirmed) or `no`. All 28 are `yes`. |
