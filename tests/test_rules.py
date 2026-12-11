"""Small tests for the rules behind the numbers. No network, no API key, no database."""
from pathlib import Path

import pandas as pd
import pytest

from src import run_phase6 as p6
from src import run_phase7 as p7
from src.config import _looks_real
from src.extract import _definition, find_claims, subject_of

ROOT = Path(__file__).resolve().parent.parent
EXPORTS = ROOT / "data" / "exports"


def strict(text):
    """The final date rule (Phase 7+): strict_hits with the year-required pattern."""
    old = p6.STRICT
    p6.STRICT = p7.STRICT_V4
    try:
        return p6.strict_hits(text, sentence=True)
    finally:
        p6.STRICT = old


# ---- date rule --------------------------------------------------------------------------------
@pytest.mark.parametrize("text", [
    "In November we hit $4 million in annualized revenue.",      # month, no year
    "This week, we hit $400M+ in ARR, adding $150M+ in ARR in Q3 alone.",  # quarter, no year
    "Since our last round in September, revenue run-rate has grown to over $1.4B.",
])
def test_month_or_quarter_without_year_does_not_count(text):
    assert strict(text) == []


@pytest.mark.parametrize("text, word", [
    ("As of January 2026, Clay crossed the $100M ARR milestone.", "January 2026"),
    ("NEW YORK, June 10, 2026 - EliseAI passed $200 million in ARR.", "June 10, 2026"),
    ("We crossed $50M ARR in Q3 2025.", "Q3 2025"),
    ("ElevenLabs closed 2025 with over $330 million in ARR.", "2025"),
])
def test_date_with_a_year_counts(text, word):
    assert any(word in w for w in strict(text))


def test_founding_or_launch_year_does_not_date_the_figure():
    assert strict("Founded in 2023, we now have $10M ARR.") == []


# ---- subject tagging --------------------------------------------------------------------------
def test_subject_tagging():
    s = "We crossed $100M ARR this week."
    assert subject_of(s, s.index("$"), {"acme"}) == "self"
    s = "Our customers grew to $10M ARR with our help."
    assert subject_of(s, s.index("$"), {"acme"}) == "customer"
    s = "Stripe reached $1B in annual recurring revenue."
    assert subject_of(s, s.index("$"), {"acme"}) == "third_party"
    s = "Revenue reached $5M ARR."
    assert subject_of(s, s.index("$"), {"acme"}) == "unclear"


def test_find_claims_on_a_small_page():
    html = "<html><body><p>Acme just passed $100M ARR.</p><p>Nothing else here.</p></body></html>"
    claims = find_claims(html, {"acme"}, "https://acme.com/blog/100m")
    assert len(claims) == 1 and claims[0]["subject"] == "self"


# ---- definition false positive ----------------------------------------------------------------
def test_means_is_not_a_definition_unless_right_after_the_metric():
    assert _definition(["That means healthy growth for our $10M ARR business."]) is None
    assert _definition(["ARR here means annual recurring revenue from active subscriptions."]) is not None


# ---- claim_type tagging (the review is in the exports) ----------------------------------------
def test_claim_type_tags_are_consistent():
    u = pd.read_csv(EXPORTS / "claims_reviewed_v5.csv", dtype=str).fillna("")
    acc = u[u.is_own_company_revenue == "yes"]
    assert set(acc.claim_type) <= {"figure", "growth_only", "milestone_heading", "ratio_or_definition"}
    fig = acc[acc.claim_type == "figure"]
    assert (fig.currency != "").all() and (fig.native_amount != "").all()
    growth = acc[acc.claim_type == "growth_only"]
    assert (growth.native_amount == "").all()
    assert len(set(fig.company)) == 28


# ---- secrets ----------------------------------------------------------------------------------
def test_env_example_has_no_real_key():
    lines = (ROOT / ".env.example").read_text(encoding="utf-8-sig").splitlines()
    vals = dict(l.split("=", 1) for l in lines if "=" in l and not l.startswith("#"))
    assert vals.get("SCRAPEOPS_API_KEY") == "your_key_here"
    assert not any(_looks_real(v) for k, v in vals.items() if "KEY" in k.upper())
    assert set(vals) == {"SCRAPEOPS_API_KEY", "PAID_FETCH_CAP", "CONCURRENCY"}
