# Contributing

Thanks for your interest.

- **Found a wrong claim?** Open an issue with the company, the page URL and what is wrong. Please quote the sentence.
- **Code changes:** keep them small. Run `python src/verify_numbers.py` and `python -m pytest -q tests` before opening a pull request.
- **Numbers:** do not edit exported files by hand. Change the code or the review judgments, re-run the steps, and write new versioned files (`*_v6`) instead of overwriting old ones. Note the change in `CHANGELOG.md`.
- **Secrets:** the ScrapeOps key goes only in `.env`, which is git-ignored. Never commit a key, logs or crawled HTML.
- **Crawling:** use the basic request first and keep `PAID_FETCH_CAP` low. Respect the sites you crawl.
