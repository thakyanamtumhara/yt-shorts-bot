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


RULE = '- COLOURS: the "COLOUR ... | made in:" lines at the end of RATES say which products are made in each colour.'
OLD = 'Shorts | 240gsm | Black: bulk ₹217 (do sau satrah)'


def prompt(lines):
    return '\n'.join([RULE, r.START, '(live website prices)', *lines, r.END, 'Bye | now'])


def test_rule_line_outside_the_block_is_not_a_rate():
    assert r.rates_in(prompt([OLD])) == [OLD]
    assert r.rates_in(RULE) == []


def run_job(monkeypatch, agents, refuse=()):
    fresh = ['Hoodie | 430gsm | Black: bulk ₹402 (chaar sau do)']

    def http(method, url, body=None, headers=None, timeout=30):
        agent_id = url.rsplit('/', 1)[1]
        if agent_id.startswith('agents?'):
            return 200, r.json.dumps({'agents': [{'agent_id': a} for a in agents]}).encode()
        if method == 'PATCH':
            if agent_id in refuse:
                return 422, b'{"detail": "no"}'
            agents[agent_id] = body['conversation_config']['agent']['prompt']['prompt']
        return 200, r.json.dumps({'conversation_config': {'agent': {'prompt': {'prompt': agents[agent_id]}}}}).encode()

    monkeypatch.setenv('ELEVENLABS_API_KEY', 'x')
    monkeypatch.setattr(r, 'rate_lines', lambda: fresh)
    monkeypatch.setattr(r, 'http', http)
    return fresh


def test_write_passes_with_a_rule_line_outside_the_block(monkeypatch):
    agents = {'a': prompt([OLD]), 'b': prompt([OLD])}
    fresh = run_job(monkeypatch, agents)
    r.main()
    assert all(r.rates_in(t) == fresh and t.startswith(RULE) and t.endswith('Bye | now') for t in agents.values())


def test_one_refused_agent_does_not_stop_the_next(monkeypatch):
    agents = {'a': prompt([OLD]), 'b': prompt([OLD])}
    fresh = run_job(monkeypatch, agents, refuse=('a',))
    try:
        r.main()
        raise AssertionError('must fail')
    except SystemExit as e:
        assert 'phone agent 1: update HTTP 422' in str(e)
    assert r.rates_in(agents['a']) == [OLD] and r.rates_in(agents['b']) == fresh
