"""Is the Replicate credit finished? Then the WWbun top bar says "Recharge Replicate"; once it is recharged the item goes.

Replicate shows no balance to a program, and its account page answers normally with no credit at all. The one honest test
is to start a job: this starts Replicate's own hello-world (a few seconds of the cheapest machine). At zero balance every
new job is refused with 402. A refusal for any other reason, or no answer, is never called a credit problem.
"""

import os
import sys
import time

import requests

from tools.urgent_actions import replicate_refused_credit, update

API = 'https://api.replicate.com/v1'
MODEL = 'replicate/hello-world'
TRIES = 3


class Refused(RuntimeError):
    def __init__(self, status, text):
        super().__init__(f'HTTP {status}: {text[:160]}')
        self.status = status


def ask(token):
    """True = a job started. Raises Refused with Replicate's answer when it did not."""
    head = {'Authorization': f'Bearer {token}', 'User-Agent': 'replicate-credit-check'}
    reply = requests.get(f'{API}/models/{MODEL}', headers=head, timeout=30)
    if not reply.ok:
        raise Refused(reply.status_code, reply.text)
    reply = requests.post(f'{API}/predictions', headers=head, timeout=30,
                          json={'version': reply.json()['latest_version']['id'], 'input': {'text': 'credit check'}})
    if not reply.ok:
        raise Refused(reply.status_code, reply.text)
    return True


def check(token, ask=ask, wait=time.sleep):
    """'ok', 'empty', or 'blind: why'."""
    why = ''
    for attempt in range(1, TRIES + 1):
        try:
            ask(token)
            return 'ok'
        except Exception as error:
            if replicate_refused_credit(error):
                return 'empty'
            why = f'HTTP {error.status}' if isinstance(error, Refused) else type(error).__name__
            if attempt < TRIES:
                wait(20 * attempt)
    return f'blind: {why}'


def main(path=None):
    answer = check(os.environ['REPLICATE_API_TOKEN'].strip())
    print(f'Replicate: {answer}')
    if answer == 'ok':
        update('replicate', {}, path=path)
    elif answer == 'empty':
        update('replicate', {'replicate_credit': 'Replicate refused a new job: no credit'}, path=path)
    else:
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
