import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'tools'))
import phone_agent_rates as r  # noqa: E402


def test_roman_words_unchanged():
    assert r.hindi_words(337) == 'teen sau saintees'
    assert r.with_words('bulk ₹205') == 'bulk ₹205 (do sau paanch)'


def test_hindi_letter_words():
    assert r.hindi_words(402, True) == 'चार सौ दो'
    assert r.hindi_words(1250, True) == 'एक हज़ार दो सौ पचास'
    assert r.hindi_words(0, True) == ''
    assert len(r.UNITS_DEV) == len(r.UNITS) == 100


def test_dev_lines_rebuild_words_from_the_figure():
    lines = ['Hoodie | 430gsm | Black: bulk ₹402 (chaar sau do); sample ₹490 (chaar sau nabbe)', 'COLOUR Black | made in: Hoodie']
    assert r.dev_lines(lines) == ['Hoodie | 430gsm | Black: bulk ₹402 (चार सौ दो); sample ₹490 (चार सौ नब्बे)', 'COLOUR Black | made in: Hoodie']
