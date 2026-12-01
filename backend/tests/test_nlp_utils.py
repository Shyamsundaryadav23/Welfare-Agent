from datetime import date, datetime, timezone

import pytest

from app.agents.nlp_utils import date_to_datetime, extract_explicit_dates, extract_numbers, number_is_grounded, quote_in_text


@pytest.mark.parametrize("text,expected", [
    ("income fell from ₹3.5 lakh to ₹2 lakh", {350000, 200000}),
    ("Rs 3,50,000", {350000}), ("3,50,000", {350000}), ("INR 240000", {240000}),
    ("2 crore", {20000000}), ("1.5 crore", {15000000}), ("50k", {50000}), ("5 thousand", {5000}),
    ("two lakh rupees", {200000}), ("a lakh", {100000}), ("3.5 Lakhs", {350000}), ("2 lacs", {200000}),
    ("I am 61 years old", {61}), ("40 percent disability", {40}), ("40% disability", {40}),
])
def test_amounts_are_expanded(text, expected):
    assert expected <= extract_numbers(text)


def test_digits_of_a_date_cannot_ground_a_value():
    t = "On 12 March 2025 my income changed"
    assert not number_is_grounded(2025, t) and not number_is_grounded(12, t)
    assert number_is_grounded(2025, "my income is 2025")


def test_grounding_rejects_values_not_in_text():
    t = "my income went from ₹3.5 lakh to ₹2 lakh"
    assert number_is_grounded(350000, t) and number_is_grounded(200000, t) and number_is_grounded(2, t)
    assert not number_is_grounded(300000, t) and not number_is_grounded(250000, t) and not number_is_grounded(3.4, t)


@pytest.mark.parametrize("text,expected", [
    ("on 2025-03-12", [date(2025, 3, 12)]), ("on 12/03/2025", [date(2025, 3, 12)]),         # day-first (India)
    ("on 12-03-2025", [date(2025, 3, 12)]), ("12 March 2025", [date(2025, 3, 12)]), ("12th of March 2025", [date(2025, 3, 12)]),
    ("March 12, 2025", [date(2025, 3, 12)]), ("Sept 5 2024", [date(2024, 9, 5)]), ("5 Jan 2024", [date(2024, 1, 5)]),
    ("from 2025-03-12 until 2025-04-01", [date(2025, 3, 12), date(2025, 4, 1)]), ("on 12/03/2025 (2025-03-12)", [date(2025, 3, 12)]),
])
def test_explicit_dates(text, expected):
    assert [m.value for m in extract_explicit_dates(text)] == expected


@pytest.mark.parametrize("text", ["last month", "yesterday", "in March", "March 2025", "2025", "31/02/2025", "2025-13-01", "32 March 2025", "I lost my job recently"])
def test_vague_or_invalid_dates_are_ignored_not_guessed(text):
    assert extract_explicit_dates(text) == []


def test_date_to_datetime_uses_local_midnight_for_past_date():
    from zoneinfo import ZoneInfo
    now = datetime(2026, 11, 2, 10, 0, tzinfo=timezone.utc)
    assert date_to_datetime(date(2025, 3, 12), now=now) == datetime(2025, 3, 12, 0, 0, tzinfo=ZoneInfo("Asia/Kolkata"))


def test_date_to_datetime_uses_current_instant_for_today_to_avoid_midnight_conflict():
    now = datetime(2026, 11, 2, 10, 55, tzinfo=timezone.utc)
    assert date_to_datetime(date(2026, 11, 2), now=now) == now


def test_quote_matching_ignores_case_and_whitespace_only():
    t = "I lost my   job,\nand my income fell"
    assert quote_in_text("i LOST my job", t) and quote_in_text("job, and my income", t)
    assert not quote_in_text("I was fired", t) and not quote_in_text("", t) and not quote_in_text("x", t)
