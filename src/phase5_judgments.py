"""Phase 5 review judgments (LLM review by Claude, written by hand after reading each sentence with its paragraph).

Writes data/review_judgments_phase5.json. data/review_judgments.json (Phase 4) is not changed.

  python -m src.phase5_judgments

Contents
- "unclear": the 89 unique claims whose subject the extractor could not tell (subject='unclear').
- "claim_type": claim_type for every accepted / unsure claim from Phase 4 (figure, growth_only, milestone_heading,
  ratio_or_definition), plus currency for non-USD figures.
- "carry_over": judgments moved to a new claim_id after the Phase 5 sentence-splitter fix.

claim_type
  figure               the sentence states an amount of the company's own revenue in a currency ($, EUR, KRW ...)
  growth_only          growth statement with no amount ("grown about 20x", "doubled every quarter", "$XM")
  milestone_heading    a label or heading naming the metric; the amount, if any, sits in the next element
  ratio_or_definition  no revenue amount: a method/definition line or a ratio (per employee, per dollar raised)
                       (not one of the three types in the Phase 5 brief; added so these rows are not forced into one)
"""
import json

from .config import DATA

OUT = DATA / "review_judgments_phase5.json"

NO = dict(is_own_company_revenue="no", gives_definition="no", gives_period="no", gives_source="no")


def no(reason, metric="ARR", note=None):
    return dict(NO, metric_type=metric, is_current_or_past_actual=None, revenue_usd=None, currency=None,
                claim_type=None, rejection_reason=reason, note=note)


def yes(metric, ctype, usd=None, period=None, definition=None, note=None, currency="USD", actual="yes"):
    return dict(is_own_company_revenue="yes", metric_type=metric, is_current_or_past_actual=actual,
                gives_definition="yes" if definition else "no", definition_evidence=definition,
                gives_period="yes" if period else "no", period_evidence=period,
                gives_source="no", source_evidence=None, revenue_usd=usd,
                currency=currency if (usd or ctype in ("figure", "milestone_heading")) else None,
                claim_type=ctype, rejection_reason=None, note=note)


HIGGS_DEF = "Higgsfield multiplies revenue from the latest four weeks by 13 (own method)"

UNCLEAR = {
    "8965675eb55b": yes("ARR", "figure", 200e6, "September 29, 2026 (post date; 'Today EliseAI is announcing')",
                        note="EliseAI funding post, bullet list of own stats"),
    "a074b0e291f7": yes("ARR", "figure", 300e6, note="about-page stat; 'tripled from $100M in 15 months' is a growth window, not a date"),
    "08cc8df27970": no("about Stripe users' companies, not Stripe's own revenue"),
    "3645c9ceb57a": no("customer revenue (Viver de IA), in BRL", "revenue"),
    "0e66e7f780ec": yes("ARR", "figure", 17e6, "in just three months (since launch; relative window)",
                        note="Series A post, own stats list"),
    "1950a9d58d4b": no("customer revenue (Viver de IA)", "revenue"),
    "cc8ce3e519bb": yes("run_rate", "milestone_heading", 1.5e9, "early November 2026",
                        note="table label; value $1.5B+ in the next cell"),
    "77476daaec8a": yes("run_rate", "ratio_or_definition", None, None, HIGGS_DEF,
                        note="explains what the run rate is; own method stated in the previous sentence"),
    "696064a2da1a": yes("run_rate", "milestone_heading", 1e9, "September",
                        note="table label; value 'More than $1 billion ... reached in September' in the next cell"),
    "d45f4d00fa17": yes("run_rate", "figure", 1e9, "September (reached in September, 18 months after launch)"),
    "41b788fcc965": yes("run_rate", "figure", 1e9, None, "calculated from the latest four weeks of revenue multiplied by 13",
                        note="FAQ answer; own method"),
    "4b0919124d51": yes("ARR", "milestone_heading", 300e6, note="about-page stat label; value $300M+ next to it"),
    "64221cb74338": yes("ARR", "figure", 100e6, note="CEO bio: 'one of the fastest companies ever to surpass $100M ARR'"),
    "07b81853d362": yes("ARR", "milestone_heading", None, currency=None,
                        note="about-page stat label; next element says '100M' with no currency symbol (not counted as a currency figure)"),
    "832d25a77a56": no("market size (analyst quote), not company revenue", "revenue", ),
    "d41be50f9359": yes("revenue", "ratio_or_definition", None, "March 2025",
                        note="revenue per employee ($500,000), not a revenue total"),
    "b3475d2d4c56": yes("ARR", "figure", 100e6, "2025 ('By the Numbers: 2025 at a Glance')"),
    "9aae8cb363ca": no("another company's revenue (Twilio)", "revenue"),
    "0c33543b3923": no("customers' reimbursement revenue", "annualized_revenue"),
    "cb918c93906c": no("another company's savings (WPP)", "revenue"),
    "61ef865cf725": no("another company's savings (WPP)", "revenue"),
    "b2f88cbe88f2": no("hypothetical example", "revenue"),
    "11e9f7e8d5c9": no("customers' revenue optimized on the platform", "revenue"),
    "65d7f03b5989": no("future target ('on track to hit $5M+')", "revenue"),
    "d3dbdef6dc1a": no("customer example (car wash)", "annualized_revenue"),
    "8f5268d5b8d1": no("customer example (fleet program)", "revenue"),
    "400eef8c9430": yes("ARR", "figure", None, "June 30, 2025 (listing date)", currency="KRW",
                        note="news listing; KRW 30 billion, not converted to dollars"),
    "46f32031ae67": yes("ARR", "figure", 10e6, "first quarter of last year (press release June 30, 2025)",
                        note="past figure; 'Press release' is the company's own label, not an outside source"),
    "fd23281e67c9": no("future target ($60M in 2026, $100M in 2027)"),
    "8f28e9d2b3b6": no("customers' (apps') revenue tracked on the platform", "revenue"),
    "7d7a21386153": no("customers' (apps') ARR tracked on the platform"),
    "b25695ae7533": no("customer app's ARR (pricing example)"),
    "4718eda96e8f": no("pricing example (customer app ARR)"),
    "f5a8ccaf4f4f": no("generic definition of a product chart"),
    "b8c25d71303a": no("guest author's app, not the company"),
    "c6cf6272e686": no("guest author's app, not the company"),
    "476612cfd53a": no("product chart name"),
    "828d49b44111": no("generic advice"),
    "56b1f4dea85a": no("example numbers", "revenue"),
    "92cf3db66ea3": no("another company's revenue (Warby Parker)", "revenue"),
    "4cbc0bc27879": no("calculator example", "revenue"),
    "1ab38ea649b5": no("customer's revenue (case study)", "revenue"),
    "86dfe9ecf0b6": no("example numbers", "revenue"),
    "7003a7dae02f": no("example numbers", "revenue"),
    "c4a054165502": no("another company's run rate (Chai)", "run_rate"),
    "44459bf2a70a": no("another company's run rate (Chai)", "run_rate"),
    "4aef02fc97ec": no("another app's revenue per download", "revenue"),
    "26fec03d6ceb": no("another company's ARR (Viktor AI)"),
    "51e8c663fe78": no("customer size segments", "revenue"),
    "0ffa4fcae59f": no("customer's future target (Trio)", "revenue"),
    "3b4457d4c6e8": no("generic statement"),
    "fd5e0219bba2": no("generic FAQ"),
    "75cc78caf8dc": no("hypothetical example"),
    "9c704bd64b68": no("customer outcome per provider", "revenue"),
    "58c50ba15f2f": no("generic statement"),
    "a19855a9a039": no("another company's revenue (Duolingo)", "revenue"),
    "9679a2d27ee2": no("formula for customers' churn exposure", "annualized_revenue"),
    "9efd79befc55": no("hypothetical example", "annualized_revenue"),
    "81e05217fba5": no("explains the example above", "annualized_revenue"),
    "20497c9fc20c": yes("ARR", "figure", 1e6, "October 2024 (about-page timeline)"),
    "5af5f2e9717d": yes("ARR", "figure", 10e6, "September 2025 (about-page timeline)"),
    "44b2e0d98ab0": yes("ARR", "figure", 20e6, "March 2026 (about-page timeline)"),
    "5934761c4a0a": yes("ARR", "figure", 50e6, "August 2026 (about-page timeline)"),
    "f9bbff1a209f": yes("ARR", "figure", 500e3, "H2 2023 (September) (about-page timeline heading)",
                        note="past figure, after YC Demo Day"),
    "a1f419142cf3": no("product demo output (customer accounts)"),
    "0f46802b4e8f": no("generic statement"),
    "4fd5a869401c": no("startup-program eligibility rule", "revenue"),
    "e956e29b1cdd": no("generic example", ),
    "5243869f9338": yes("ARR", "figure", 100e6,
                        note="talk title at AWS re:Invent (Dec 3 is the talk date, not the figure's date)"),
    "0f77a35cec53": no("founder's past company (Vauban)", "revenue"),
    "0c35031f0382": no("another company's revenue (Klarna)", "revenue"),
    "1ee91c102cad": no("portfolio companies' revenue (PE clients)", "revenue"),
    "441584bce84a": no("hypothetical example", "revenue"),
    "d0075842ab3e": no("law threshold", "revenue"),
    "52f03d2f7b23": yes("ARR", "growth_only", None, "this year (post 'Closing out 2025')",
                        note="'$XM' placeholder, no number; next to '32x ARR growth'"),
    "c05010d75035": no("customer outcome (denial reductions)", "annualized_revenue"),
    "caecf3023280": yes("ARR", "figure", 1.5e6, note="seed press release; no date tied to the figure"),
    "991e70b05b95": no("customer's revenue (Rohlik Group)", "revenue"),
    "5fa82a5e69a7": no("calculator example", "revenue"),
    "4b64e5636810": no("hypothetical example", "revenue"),
    "1412093a1e53": no("customer outcome", "revenue"),
    "a9b1b02f4e36": no("hypothetical example", "run_rate"),
    "1dc3899ec528": no("customer example", "revenue"),
    "325c9bee16fa": no("customer size label"),
    "b41ea2a6c7d7": no("customer size label", "revenue"),
    "2977281a7a84": no("hypothetical scenario", "revenue"),
    "260f7fae5b98": yes("run_rate", "figure", 100e6, "Dec 1, 2026 (listing date)", note="news listing headline"),
    "140990b4b3f4": yes("run_rate", "figure", 100e6, "December 1, 2026 (press release date next to headline)"),
    "21c5d28bb7b2": yes("run_rate", "figure", 100e6, note="stat block on the press release page"),
}

# claim_type for Phase 4 accepted / unsure claims that are NOT plain figures (every other accepted claim is 'figure').
# The two spot-check disagreements (Higgsfield 0831a0d8aec2, Serval a931c93aece4) are growth_only; the same
# pattern was then looked for in every accepted claim.
CLAIM_TYPE = {
    "0831a0d8aec2": ("growth_only", "Higgsfield 'grown about 20x' (human spot check: disagree)"),
    "a931c93aece4": ("growth_only", "Serval 'doubled every quarter' (human spot check: disagree)"),
    "f040821548ef": ("growth_only", "Serval, same statement on another page"),
    "9094a6c29d37": ("growth_only", "Jasper 'nearly doubled its enterprise ARR'"),
    "343bedf0f25c": ("growth_only", "Jasper 'nearly doubled our enterprise ARR'"),
    "3650e51a630c": ("growth_only", "Ambient.ai 'doubles new ARR'"),
    "1d6e6b10fbfc": ("growth_only", "Ambient.ai '90% ARR growth in fiscal year 2026'"),
    "94747984be02": ("growth_only", "Gigs 'significantly increased its ARR'"),
    "49d035792d69": ("growth_only", "Blee 'grew ARR 10x between June 2025 and June 2026'"),
    "307d7385cfde": ("growth_only", "Canva '300% increase in expected ARR' (unsure in Phase 4)"),
    "804c6f6ef12a": ("ratio_or_definition", "HeyGen '$2.70 in ARR for every dollar of equity raised' (ratio)"),
    "490c2bab9e36": ("ratio_or_definition", "Higgsfield method line, no amount"),
    "3a382e8347a5": ("ratio_or_definition", "Higgsfield definition line, no amount"),
}
# Non-USD figures: counted as figures, not converted to dollars.
CURRENCY = {"ef3623e43e49": "KRW", "3db84dc7aa98": "KRW", "e1ac8cd25171": "KRW", "71c8135a4881": "KRW",
            "56e1b1c30929": "EUR"}


def main():
    OUT.write_text(json.dumps({"unclear": UNCLEAR, "claim_type": {k: {"claim_type": t, "note": n}
                                                                    for k, (t, n) in CLAIM_TYPE.items()},
                               "currency": CURRENCY}, indent=1, ensure_ascii=False), encoding="utf-8")
    c = {}
    for v in UNCLEAR.values():
        c[v["is_own_company_revenue"]] = c.get(v["is_own_company_revenue"], 0) + 1
    print(f"wrote {OUT.name}: unclear {len(UNCLEAR)} {c}; claim_type overrides {len(CLAIM_TYPE)}; currency {len(CURRENCY)}")


if __name__ == "__main__":
    main()
