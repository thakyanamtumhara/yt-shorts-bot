import json
from pathlib import Path
import tempfile
import unittest

from tools.story_short import cut, dub


def recording(turns):
    """A pretend dialogue take: 0.1 s for every character, turns one after the other."""
    chars, segments = [], []
    for index, text in enumerate(turns):
        begin = len(chars)
        chars += list(text)
        segments.append({'dialogue_input_index': index, 'character_start_index': begin, 'character_end_index': len(chars),
                         'start_time_seconds': begin / 10, 'end_time_seconds': len(chars) / 10})
    return {'alignment': {'characters': chars, 'character_start_times_seconds': [n / 10 for n in range(len(chars))],
                          'character_end_times_seconds': [(n + 1) / 10 for n in range(len(chars))]}, 'segments': segments}


class Dub(unittest.TestCase):
    def test_stage_directions_are_never_words(self):
        words, _ = dub.spoken_words(recording(['[big laugh] वज़न देखा है?']), 0)
        self.assertEqual([word[0] for word in words], ['वज़न', 'देखा', 'है?'])

    def test_a_direction_right_against_a_word(self):
        words, _ = dub.spoken_words(recording(['बस करो![slow] GSM']), 0)
        self.assertEqual([word[0] for word in words], ['बस', 'करो!', 'GSM'])

    def test_the_second_turn_starts_at_its_own_time(self):
        words, segment = dub.spoken_words(recording(['हट पतले!', 'अरे अरे']), 1)
        self.assertEqual([word[0] for word in words], ['अरे', 'अरे'])
        self.assertAlmostEqual(words[0][1], segment['start_time_seconds'])

    def test_one_caption_word_for_three_spoken(self):
        self.assertEqual(dub.written('Toh 180.~3'), [('Toh', 1), ('180.', 3)])

    def test_a_caption_that_does_not_fit_the_voice_stops(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / 'one.json').write_text(json.dumps(recording(['हट पतले!'])))
            with self.assertRaises(ValueError):
                dub.lay([{'who': 'bhai', 'take': 'one', 'turn': 0, 'at': 1, 'say': 'Hatt'}], folder, Path(folder) / 'x.wav')


class Captions(unittest.TestCase):
    def words(self, text):
        return [{'text': word, 'start': index, 'end': index + 1} for index, word in enumerate(text.split())]

    def test_groups_break_after_a_sentence(self):
        self.assertEqual([[word['text'] for word in group] for group in cut.chunks(self.words('Bas karo dono! GSM matlab kapde ka wazan'))],
                         [['Bas', 'karo', 'dono!'], ['GSM', 'matlab', 'kapde'], ['ka', 'wazan']])

    def test_captions_never_overlap(self):
        people = {'a': {'colour': '#FFB020'}, 'b': {'colour': '#6FC8FF'}}
        states = cut.caption_states([{'who': 'a', 'text': 'Hatt patle! Order mera hai!', 'start': 1.0, 'end': 3.0},
                                     {'who': 'b', 'text': 'Kamzor nahi!', 'start': 3.1, 'end': 4.0}], people)
        for current, following in zip(states, states[1:]):
            self.assertLessEqual(current[1], following[0] + 1e-6)

    def test_every_caption_fits_the_screen(self):
        image = cut.words_image(['Washing', 'machine-ka-kisi-ne', 'bataya!'], 1, (255, 255, 255, 255))
        self.assertLessEqual(image.width, cut.W)


if __name__ == '__main__':
    unittest.main()
