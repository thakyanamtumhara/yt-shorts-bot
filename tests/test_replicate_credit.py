import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from tools import replicate_credit as credit, urgent_actions


class ReplicateCredit(unittest.TestCase):
    def answer(self, *results):
        turns = iter(results)

        def ask(_):
            result = next(turns)
            if isinstance(result, Exception):
                raise result
            return result
        return credit.check('token', ask=ask, wait=lambda _: None)

    def test_only_a_credit_refusal_is_called_empty(self):
        self.assertEqual(self.answer(True), 'ok')
        self.assertEqual(self.answer(credit.Refused(402, 'You have insufficient credit to run this model.')), 'empty')
        self.assertEqual(self.answer(TimeoutError(), credit.Refused(502, 'x'), True), 'ok')
        self.assertEqual(self.answer(*[credit.Refused(429, 'Request was throttled.')] * 3), 'blind: HTTP 429')
        self.assertEqual(self.answer(*[credit.Refused(401, 'Unauthenticated')] * 3), 'blind: HTTP 401')

    def test_the_bar_item_comes_and_goes_and_leaves_others_alone(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict('os.environ', {'REPLICATE_API_TOKEN': 'x'}):
            path = Path(folder) / 'urgent.json'
            urgent_actions.update('content_watch', {'auto_short_stopped': 'e'}, path=path)
            ids = lambda: [item['id'] for item in json.loads(path.read_text())['items']]
            for state, code, shown in (('empty', 0, True), ('blind: HTTP 500', 1, True), ('ok', 0, False), ('blind: HTTP 500', 1, False)):
                with mock.patch.object(credit, 'check', return_value=state):
                    self.assertEqual(credit.main(path), code)
                self.assertEqual('replicate_credit' in ids(), shown)
                self.assertIn('auto_short_stopped', ids())


if __name__ == '__main__':
    unittest.main()
