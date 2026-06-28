"""Routing behaviour: correctness, priority, determinism, fallback."""
from __future__ import annotations

import pytest


@pytest.mark.parametrize(
    "utterance,expected",
    [
        ("I'd like to book an appointment", "booking"),
        ("can I make a booking please", "booking"),
        ("I need to cancel my appointment", "cancel"),
        ("I want to reschedule to next week", "reschedule"),
        ("where are my blood test results", "lab_results"),
        ("question about my bill", "billing"),
        ("do you accept my insurance", "insurance"),
        ("I need to see a cardiologist", "dept_cardiology"),
        ("my child has a fever, child doctor", "dept_pediatrics"),
        ("what are the visiting hours", "visiting_hours"),
        ("where is the hospital located", "directions"),
        ("is there parking", "parking"),
        ("hello there", "greeting"),
        ("thanks so much", "thanks"),
        ("can I talk to a real person", "human_handoff"),
        ("my name is John Smith", "provide_name"),
        ("my number is 9876543210", "provide_phone"),
        # spelling variants (American + British) must both route
        ("I need a pediatric doctor", "dept_pediatrics"),
        ("I need a paediatrician", "dept_pediatrics"),
        ("see an orthopedic specialist", "dept_orthopedics"),
        ("see an orthopaedic surgeon", "dept_orthopedics"),
        ("gynaecologist please", "dept_gynecology"),
    ],
)
def test_routes_to_expected_intent(router, utterance, expected):
    assert router.route(utterance).intent_id == expected


@pytest.mark.parametrize(
    "utterance,expected",
    [
        # When an utterance names a SPECIFIC service, it must beat generic booking.
        ("book a cardiology appointment", "dept_cardiology"),
        ("gynaecologist appointment", "dept_gynecology"),
        ("book a blood test", "lab_test_booking"),
        ("schedule a video consultation", "telemedicine"),
        # ...but a bare booking request still falls to the generic flow.
        ("I want an appointment", "booking"),
        # Action on an existing appointment beats the department.
        ("reschedule my cardiology appointment", "reschedule"),
        ("is my appointment confirmed", "appointment_status"),
        ("can I come without an appointment", "walk_in"),
        # "results" query must beat "book a test".
        ("where are my blood test results", "lab_results"),
    ],
)
def test_priority_disambiguation(router, utterance, expected):
    assert router.route(utterance).intent_id == expected


def test_emergency_beats_booking_via_priority(router):
    # Even though "appointment" appears, emergency must win on priority.
    r = router.route("chest pain, I have an appointment later")
    assert r.intent_id == "emergency"


def test_unmatched_uses_fallback(router):
    r = router.route("qwerty zxcvb nonsense flooble")
    assert r.intent_id == "fallback"
    assert r.matched is False


def test_empty_utterance_is_fallback(router):
    assert router.route("   ").matched is False


def test_routing_is_deterministic(router):
    a = router.route("I want to book an appointment")
    b = router.route("I want to book an appointment")
    assert a == b


def test_system_prompt_contains_persona_and_task(router):
    r = router.route("I want to book an appointment")
    assert "Sara" in r.system_prompt          # persona present
    assert "BOOK" in r.system_prompt          # task instruction present
    assert "# Your task for this turn" in r.system_prompt


def test_case_insensitive(router):
    assert router.route("BOOK AN APPOINTMENT").intent_id == "booking"
