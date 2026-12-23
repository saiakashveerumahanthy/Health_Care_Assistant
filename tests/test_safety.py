import pytest

from app.safety import clean_user_text, looks_like_emergency


@pytest.mark.parametrize("text", [
    "My dad has chest pain right now",
    "she can't breathe",
    "she can\u2019t breathe",
    "I can not breathe",
    "my chest hurts",
    "my chest is really tight",
    "he fainted",
    "my son is choking",
    "I think he is having a stroke",
    "There is severe bleeding from the wound",
    "I want to kill myself",
])
def test_emergencies_detected(text):
    assert looks_like_emergency(text)


@pytest.mark.parametrize("text", [
    "What are the visiting hours?",
    "How do I pay my bill?",
    "Does the cafe serve artichoke soup?",
    "Book a cardiology appointment for Maria Rivera",
])
def test_normal_questions_not_flagged(text):
    assert not looks_like_emergency(text)


def test_clean_user_text_trims_and_limits():
    assert clean_user_text("  hi\x00 there  ", 100) == "hi there"
    assert len(clean_user_text("a" * 5000, 2000)) == 2000
