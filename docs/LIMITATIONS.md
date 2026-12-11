# Limitations

## What the numbers cover

- **Own websites only.** No press coverage, investor decks, interviews, social media or filings.
- **Not every page.** The homepage, pricing, about, blog and press pages linked from it, and up to 15 posts per company. A figure on another page is missed.
- **One crawl.** Pages were fetched once, in late 2026. Sites change.
- **The sample.** 961 companies from four public lists; 939 could be read. 84% (787 of 939) are YC companies with 5 or more people. The results do not describe all AI companies.
- **English text.** Claims in other languages, or a figure with no revenue word near it, are missed.

## How claims were judged

- **LLM review.** Claude (an LLM) reviewed each claim. One person checked 20 random rows (18 agree) and the quoted claim of all 28 companies with a figure (28 confirmed). The rest was not checked by a person.
- **Date rule.** "Date with a year" is a regex rule (a full date, or a month, quarter or fiscal year with a year), checked by reading every hit. A month or quarter with no year does not count. A date must belong to the figure being quoted.
- **Source detection.** Rule-based word list, then the reviewer's judgment. We found no outside source; that is not proof there is none.
- **Dates.** Page dates can be update dates. Wayback first-seen dates are the earliest snapshot we checked (at most 8 per page); the real date can be earlier.
- **Currencies.** Non-USD figures (MarqVision, Zeit AI) are counted but not converted.

## What cannot be claimed

- Anything about companies' real revenue. We record what they say, not whether it is true.
- That companies "hide" or "inflate" numbers. Not stating a figure on a website is normal for private companies.
- That a named company "does not define" its number. The crawl may have missed a page.
- Any trend over time. There are too few companies, and the dates are page or Wayback dates.
- That growth-only lines are revenue figures. "Doubled" gives no amount.
- That "run rate" claims are less honest than "ARR" claims. Both are unaudited, company-chosen measures.
- Comparisons between the source lists in headlines (the lists are small).

## Reproducing

- `python src/verify_numbers.py` recomputes every headline number from `data/exports/` with no network and no key.
- The crawled HTML (`data/raw/`) and the working database (`data/arr_audit.db`) are not in the repo (copyright and size). Re-running the review steps needs a new crawl, which costs ScrapeOps credits and will find a changed web.
- The company-list step (`src.build_list`) fetches the four public list pages and Wikidata directly, not through ScrapeOps. Company websites and Wayback lookups go through ScrapeOps.
