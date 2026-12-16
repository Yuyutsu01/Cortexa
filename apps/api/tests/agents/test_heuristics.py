"""Deterministic agent logic (used when no model is configured)."""

from app.agents.sales import (
    QUALIFY_THRESHOLD,
    heuristic_conversation,
    heuristic_enrichment,
    heuristic_qualification,
)


def lead(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "full_name": "Dana Rivera",
        "email": "dana@northwindlogistics.com",
        "title": "VP of Operations",
        "company": None,
        "website": None,
        "attributes": {},
        "status": "new",
    }
    return base | overrides


def test_enrichment_infers_company_seniority_and_persona() -> None:
    result = heuristic_enrichment(lead())
    assert result.company == "Northwindlogistics"
    assert result.seniority == "vp"
    assert result.department == "operations"
    assert result.persona == "economic_buyer"
    assert result.is_business_email is True
    assert result.industry == "Logistics"


def test_enrichment_does_not_treat_free_email_as_company() -> None:
    result = heuristic_enrichment(lead(email="dana@gmail.com", title="Student"))
    assert result.company is None
    assert result.is_business_email is False
    assert result.seniority == "unknown"


def test_qualification_scores_buying_signals_high() -> None:
    interactions = [
        {
            "direction": "inbound",
            "subject": "Pricing and demo",
            "body": "We have budget approved and need to replace our current tool this quarter. "
            "Can we schedule a demo and get pricing for 50 seats?",
        }
    ]
    result = heuristic_qualification(lead(), interactions)
    assert result.score >= 70
    assert result.recommended_next_action == "schedule_meeting"
    assert "demo" in result.need.evidence


def test_qualification_without_signals_is_nurture() -> None:
    result = heuristic_qualification(lead(title="Analyst", email="a@gmail.com"), [])
    assert result.score < QUALIFY_THRESHOLD
    assert result.recommended_next_action == "nurture"


def test_qualification_negative_signal_disqualifies() -> None:
    interactions = [{"direction": "inbound", "body": "Please remove me, we are not interested."}]
    result = heuristic_qualification(lead(), interactions)
    assert result.recommended_next_action == "disqualify"


def test_conversation_analysis_extracts_questions_and_objections() -> None:
    insight = heuristic_conversation(
        "Thanks for the overview! The price seems too expensive for us. "
        "Do you support SSO? Could we schedule a call this week?"
    )
    assert insight.intent == "meeting_request"
    assert insight.requests_meeting
    assert insight.urgency == "high"
    assert "Do you support SSO?" in insight.questions
    assert any("expensive" in o for o in insight.objections)


def test_conversation_analysis_detects_disinterest() -> None:
    insight = heuristic_conversation("We are not interested, please unsubscribe us.")
    assert insight.intent == "not_interested"
    assert insight.sentiment < 0
