from datetime import date
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

from tools import content_watch
from tools.answer_short import run
from tools.story_short import cut, dub, report, waiting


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

    def test_a_phrase_lands_on_its_seconds_and_stays_human(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(dub.subprocess, 'run'):
            (Path(folder) / 'one.json').write_text(json.dumps(recording(['हट पतले! आज का order'])))
            line = {'who': 'bhai', 'take': 'one', 'turn': 0, 'words': [2, 5], 'at': 4.0, 'until': 4.2, 'say': 'Aaj ka order'}
            caption = dub.lay([line], folder, Path(folder) / 'x.wav')[0]
            self.assertEqual([word['text'] for word in caption['words']], ['Aaj', 'ka', 'order'])
            self.assertAlmostEqual(caption['start'], 4.0)
            command = dub.subprocess.run.call_args[0][0]
            self.assertIn(f'atempo={dub.TEMPO[1]:.4f}', ' '.join(command))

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
        self.assertEqual([[word['text'] for word in group] for group in cut.chunks(self.words('quality ka number nahi.'))], [['quality', 'ka'], ['number', 'nahi.']])

    def test_captions_never_overlap(self):
        people = {'a': {'colour': '#FFB020'}, 'b': {'colour': '#6FC8FF'}}
        states = cut.caption_states([{'who': 'a', 'text': 'Hatt patle! Order mera hai!', 'start': 1.0, 'end': 3.0},
                                     {'who': 'b', 'text': 'Kamzor nahi!', 'start': 3.1, 'end': 4.0}], people)
        for current, following in zip(states, states[1:]):
            self.assertLessEqual(current[1], following[0] + 1e-6)

    def test_a_phrase_starts_and_ends_where_the_voice_does(self):
        loud = [0] * 10 + [900] * 30 + [0] * 10 + [900] * 5 + [0] * 20
        self.assertEqual(dub.heard(0.3, 1.0, 0.0, 1.0, loud), (0.2, 0.8))
        self.assertEqual(dub.heard(0.3, 0.7, 0.26, 0.72, loud), (0.26, 0.72))
        self.assertEqual(dub.heard(0.56, 0.7, 0.0, 1.0, []), (0.56, 0.7))
        self.assertAlmostEqual(dub.next_sound(0.8, 1.3, loud), 1.0)

    def test_word_times_come_from_what_was_heard(self):
        text = '[sad] सौ piece!'
        take = {'segments': [{'dialogue_input_index': 0, 'character_start_index': 0, 'character_end_index': len(text)}],
                'alignment': {'characters': list(text), 'character_start_times_seconds': [n / 10 for n in range(len(text))],
                              'character_end_times_seconds': [(n + 1) / 10 for n in range(len(text))]}}
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / 'a.json').write_text(json.dumps(take))
            own = dub.spoken_words(dub.open_take(folder, 'a'), 0)[0]
            word = {'type': 'word', 'text': 'Piece.', 'start': own[1][1] + 0.4, 'end': own[1][2] + 0.4}
            (Path(folder) / 'a-heard.json').write_text(json.dumps({'words': [{'type': 'word', 'text': '100', 'start': 1.1, 'end': 1.2}, word]}))
            with self.assertRaises(ValueError):
                dub.open_take(folder, 'a')
            word['start'], word['end'] = own[1][1] + 0.4, own[1][2] + 0.4
            (Path(folder) / 'a-heard.json').write_text(json.dumps({'words': [{'type': 'word', 'text': 'सौ', 'start': 1.0, 'end': 1.2}, word]}))
            moved = dub.spoken_words(dub.open_take(folder, 'a'), 0)[0]
        self.assertEqual([item[0] for item in moved], [item[0] for item in own])
        self.assertAlmostEqual(moved[1][1], own[1][1] + 0.4)
        self.assertAlmostEqual(moved[0][1], 1.0)

    def test_a_heavy_cover_gets_a_small_copy_for_youtube(self):
        import os
        with tempfile.TemporaryDirectory() as folder:
            cover = Path(folder) / 'x-cover.png'
            cut.Image.frombytes('RGB', (1080, 1920), os.urandom(1080 * 1920 * 3)).save(cover)
            small = Path(waiting.small_cover(cover))
            self.assertEqual(small.name, 'x-cover_youtube.png')
            self.assertLess(small.stat().st_size, cover.stat().st_size / 2)
            cut.Image.new('RGB', (108, 192)).save(cover)
            self.assertIsNone(waiting.small_cover(cover))

    def test_every_waiting_story_is_finished(self):
        for path in waiting.QUEUE.glob('*.json'):
            waiting.read(path)

    def test_the_monday_report_compares_both_kinds_and_says_when_none_waits(self):
        today = date(2027, 1, 4)
        published = [{'date': '2026-12-25', 'kind': 'story', 'youtube': 's', 'instagram': 'S'}, {'date': '2026-12-26', 'youtube': 'a', 'instagram': 'A'},
                     {'date': '2027-01-03', 'youtube': 'new'}, {'date': '2026-11-01', 'youtube': 'old'}]
        shorts = report.counted(published, today)
        self.assertEqual([(item['youtube'], item['kind']) for item in shorts], [('s', 'story'), ('a', 'answer')])
        youtube = {'s': {'views': 900, 'likes': 9, 'comments': 3}, 'a': {'views': 100, 'likes': 1, 'comments': 0}}
        text = report.message(shorts, youtube, {'S': {'views': 5}}, [], today)
        self.assertIn('YouTube @sale91_com · Stories (1): 900 views, 9 likes, 3 comments', text)
        self.assertIn('Instagram · Normal (0): none yet', text)
        self.assertIn('No story is waiting', text)
        text = report.message(shorts, youtube, {}, [{'day': '2027-01-06', 'title_instagram': 'X'}], today)
        self.assertIn('Waiting: 1. Next: Wed 06 Jan, X', text)

    def test_ink_is_there_only_while_its_thing_is(self):
        ink = [{'text': 'L', 'size': 80, 'colour': '#2A1B12', 'keys': [[1, 300, 500], [2, 300, 600]]}]
        for at, seen in ((0.9, False), (1.5, True), (2.0, False)):
            image = cut.Image.new('RGBA', (cut.W, cut.H), (255, 255, 255, 255))
            cut.inked(image, at, ink)
            box = cut.Image.eval(image.convert('L'), lambda value: 255 - value).getbbox()
            self.assertEqual(bool(box), seen)
            if box:
                self.assertAlmostEqual((box[1] + box[3]) / 2, 550, delta=25)

    def test_every_caption_fits_the_screen(self):
        image = cut.words_image(['Washing', 'machine-ka-kisi-ne', 'bataya!'], 1, (255, 255, 255, 255))
        self.assertLessEqual(image.width, cut.W)


class Queue(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name)
        self.video, self.cover = b'video', b'cover'
        self.story = {'format': 'story-short-v1', 'id': 'one', 'day': '2026-12-26', 'approved_sha256': hashlib.sha256(self.video).hexdigest(),
                      'video_url': waiting.HOME + 'one.mp4', 'cover_url': waiting.HOME + 'one.png', 'cover_sha256': hashlib.sha256(self.cover).hexdigest(),
                      'seconds': 30, 'title_youtube': 'T', 'title_instagram': 'I', 'description': 'D', 'tags': ['a'], 'cover': ['A'],
                      'comment_question': 'Kaunsa?', 'owner_comment': 'Hum Hoodie wale. Aap?', 'ig_caption': 'Caption', 'search_phrase': '180 vs 240',
                      'intent_key': 'story-one', 'lines': [{'say': 'x'}], 'fact_ids': []}
        self.write()
        self.today = date(2026, 12, 26)

    def write(self):
        (self.path / 'one.json').write_text(json.dumps(self.story))

    def due(self, published=()):
        return waiting.due(self.today, list(published), self.path, log=lambda *_: None)

    def get(self, url, timeout):
        reply = mock.Mock(content=self.video if url.endswith('.mp4') else self.cover)
        reply.raise_for_status = lambda: None
        return reply

    def test_only_on_its_day_and_only_once(self):
        self.assertEqual(self.due()['id'], 'one')
        self.assertIsNone(self.due([{'story': 'one'}]))
        self.today = date(2026, 12, 25)
        self.assertIsNone(self.due())

    def test_an_unfinished_story_never_goes(self):
        self.story['ig_caption'] = ''
        self.write()
        self.assertIsNone(self.due())

    def test_only_the_approved_file_goes_out(self):
        with mock.patch.object(waiting.requests, 'get', self.get):
            plan, report, entry = waiting.bring(self.story, self.path)
            self.assertEqual(Path(report['final']).read_bytes(), self.video)
            self.assertEqual(entry['kind'], 'story')
            self.assertEqual(run.owner_comment(plan), 'Hum Hoodie wale. Aap?')
            self.assertEqual(run.instagram_caption(plan), 'Caption')
            self.video = b'another video'
            with self.assertRaises(waiting.StoryHold):
                waiting.bring(self.story, self.path)

    def published(self, small='', **more):
        """What publish() does with this story when every place answers yes. `small` = the SALE91_YOUTUBE switch."""
        self.story.update(more)
        self.write()
        with mock.patch.object(waiting.requests, 'get', self.get):
            plan, report, entry = waiting.bring(self.due(), self.path)
        ds = mock.MagicMock(COVER_META={}, SCHEDULE_PUBLISH=True, TOPIC_HISTORY_FILE='none')
        ds.upload_to_youtube.return_value = ('A' * 11, 'link')
        ds.cross_post_to_instagram.return_value = '123'
        ds.publish_fb_reel.return_value = '456'
        with mock.patch.dict(sys.modules, {'daily_short': ds}), mock.patch('tools.daily_topic_selection.consume_uploaded_topic'), \
                mock.patch.dict('os.environ', {'SALE91_YOUTUBE': small}), \
                mock.patch('tools.youtube_status.post_daily_ai_comment'):
            went = run.publish(plan, report, log=lambda *_: None)
        return ds, went, entry

    def test_a_story_booked_on_main_is_not_uploaded_a_second_time(self):
        ds, went, entry = self.published(main_youtube='M' * 11)
        ds.upload_to_youtube.assert_not_called()
        self.assertEqual(went, {'youtube': None, 'instagram': '123', 'facebook': '456', 'telegram': True})
        self.assertEqual(entry['main_youtube'], 'M' * 11)
        history = {'published': [{**entry, **went, 'date': '2026-12-26'}], 'refused': []}
        self.assertTrue(run.out_today(history, self.today))
        self.assertIsNone(self.due(history['published']))
        (self.path / 'answer_history.json').write_text(json.dumps(history))
        self.assertEqual(content_watch.last_short(self.path), self.today)

    def test_the_small_channel_gets_no_copy_unless_it_is_switched_on(self):
        for switch in ('', 'off', 'yes'):
            ds, went, _ = self.published(switch)
            ds.get_youtube_service.assert_called_once()
            ds.check_past_engagement.assert_called_once()
            ds.upload_to_youtube.assert_not_called()
            self.assertEqual(went, {'youtube': None, 'instagram': '123', 'facebook': '456', 'telegram': True})
            self.assertIsNone(ds.save_ig_upload_record.call_args.kwargs['bot_youtube_id'])

    def test_switched_on_a_story_without_a_main_video_goes_to_the_small_channel(self):
        ds, went, entry = self.published('on')
        ds.upload_to_youtube.assert_called_once()
        self.assertEqual(went['youtube'], 'A' * 11)
        self.assertNotIn('main_youtube', entry)

    def test_a_wrong_main_id_stops_the_story(self):
        self.story['main_youtube'] = 'booked'
        self.write()
        self.assertIsNone(self.due())

    def test_the_monday_report_reads_a_story_from_main(self):
        shorts = report.counted([{'date': '2026-12-25', 'kind': 'story', 'youtube': None, 'main_youtube': 'm', 'instagram': 'S'},
                                 {'date': '2026-12-26', 'youtube': 'a', 'instagram': 'A'}], date(2027, 1, 4))
        numbers = {'m': {'views': 4000, 'likes': 40, 'comments': 7}, 'a': {'views': 100, 'likes': 1, 'comments': 0}}
        text = report.message(shorts, numbers, {}, [], date(2027, 1, 4))
        self.assertIn('Main YouTube · Stories (1): 4,000 views, 40 likes, 7 comments', text)
        self.assertIn('YouTube @sale91_com · Normal (1): 100 views', text)
        self.assertNotIn('YouTube @sale91_com · Stories', text)

    def test_another_series_in_the_queue_is_never_counted_as_a_story(self):
        self.story.update(series='free-designs', main_youtube='B' * 11)
        self.write()
        with mock.patch.object(waiting.requests, 'get', self.get):
            entry = waiting.bring(self.due(), self.path, self.today)[2]
        self.assertEqual((entry['kind'], entry['series'], entry['main_youtube']), ('story', 'free-designs', 'B' * 11))
        day = date(2027, 1, 4)
        shorts = report.counted([{**entry, 'youtube': None, 'instagram': 'F'},
                                 {'date': '2026-12-25', 'kind': 'story', 'main_youtube': 'm', 'instagram': 'S'}], day)
        text = report.message(shorts, {'m': {'views': 40}, 'B' * 11: {'views': 9000}}, {'F': {'views': 700}, 'S': {'views': 5}},
                              [{**self.story, 'day': '2027-01-09'}], day)
        self.assertIn('Main YouTube · Stories (1): 40 views', text)
        self.assertIn('Main YouTube · Free designs (1): 9,000 views', text)
        self.assertIn('Instagram · Free designs (1): 700 views', text)
        self.assertIn('Only 1 stories counted', text)
        self.assertIn('No story is waiting', text)
        self.assertNotIn('Main YouTube · Normal', text)

    def test_a_wrong_series_or_no_fact_list_stops_the_file(self):
        for change in ({'series': 'Free Designs'}, {'series': ''}, {'fact_ids': None}):
            story = {**self.story, **change}
            if story['fact_ids'] is None:
                del story['fact_ids']
            (self.path / 'one.json').write_text(json.dumps(story))
            self.assertIsNone(self.due(), change)

    def test_the_monday_report_goes_out_when_no_short_is_on_the_small_channel(self):
        history = {'published': [{'date': '2027-01-08', 'youtube': None, 'instagram': 'A'}]}
        (self.path / 'answer_history.json').write_text(json.dumps(history))
        sent = []
        with mock.patch.object(report, 'ROOT', self.path), mock.patch.object(report, 'counted', lambda published, today: [{**published[0], 'kind': 'answer'}]), \
                mock.patch.object(report, 'youtube_numbers', side_effect=AssertionError('no YouTube read is needed')), \
                mock.patch.object(report, 'instagram_numbers', lambda ids: {'A': {'views': 1700}}), \
                mock.patch.object(report.waiting, 'QUEUE', self.path / 'none'), mock.patch.object(report, 'send', sent.append):
            self.assertEqual(report.main(), 0)
        self.assertNotIn('@sale91_com', sent[0])
        self.assertIn('Instagram · Normal (1): 1,700 views', sent[0])

    def test_a_story_that_missed_its_day_goes_out_soon_after(self):
        day = self.today
        for later, there in ((1, True), (3, True), (4, False)):
            self.today = date.fromordinal(day.toordinal() + later)
            self.assertEqual(bool(self.due()), there)
        self.today = day
        with mock.patch.object(waiting.requests, 'get', self.get):
            entry = waiting.bring(self.due(), self.path, date(2026, 12, 29))[2]
        self.assertEqual(entry['date'], '2026-12-29')

    def test_a_broken_story_gives_the_day_back_to_an_answer(self):
        with mock.patch.object(waiting, 'QUEUE', self.path), mock.patch.object(waiting, 'due', side_effect=RuntimeError('x')):
            self.assertIsNone(run.story_for(self.today, {'published': []}, log=lambda *_: None))

    def test_the_series_name_wins_over_a_word_in_the_title(self):
        source = (run.ROOT / 'daily_short.py').read_text(encoding='utf-8')
        for name in ('TOPIC_SERIES_TAGS', 'SERIES_PLAYLISTS', 'IG_NICHE_HASHTAGS'):
            self.assertRegex(source, name + r' = \{\n(    #.*\n)?    "godam_ke_kisse"')

    def test_a_story_never_rests_an_answer(self):
        history = {'published': [{'date': '2026-12-25', 'kind': 'story', 'intent_key': 's', 'youtube': 'x'}], 'refused': []}
        self.assertEqual(run.taken(history, self.today), [])
        self.assertEqual(run.answered_before(history, self.today), [])
        self.assertTrue(run.out_today(history, date(2026, 12, 25)))


if __name__ == '__main__':
    unittest.main()
