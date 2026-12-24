"""The daily answer Short, start to finish.

    python -m tools.answer_short.run            plan → voice → real-picture video → final look → publish
    ANSWER_DRY=1 ...                            everything except publishing (files stay in answer_out/)
    ANSWER_PLAN=path.json ...                   use a written plan instead of asking the writer (still checked)
    ANSWER_QUESTION="t shirt size chart" ...    the writer answers this one searched question (hand test runs)

A searched buyer question is answered from today's live facts over our own product videos and photos, with a real
page of our own website on a line or two when the answer lives there (screens.py). No AI picture
is generated, so there is no clip bill and no "the picture does not match" stop. Publishing reuses the old daily
pipeline's upload code (same accounts, same AI-voice disclosure, same cover, same owner comment).
"""

from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / 'answer_out'
HISTORY = ROOT / 'answer_history.json'
IST = timezone(timedelta(hours=5, minutes=30))
HOLD_DAYS = 14
BANK_MAX_AGE = 21
# An answered buyer decision rests, then may be answered again with that day's live rates and other clips. The facts
# answer a fixed number of buyer decisions (counted 1-Dec-2026: 23 in all, 16 by the strictest reading), so the old
# rule that rested every answer for ever would have stopped the Shorts once each was answered (late Dec-2026). Now
# only the newest RESTING_MAX answers rest (REST_DAYS only matters if Shorts are rare), plus at most REFUSED_MAX
# rested hard questions: 8 + 4 stays under 16. The writer still takes a never-answered decision first and an old one
# only when none is left. If the facts shrink (a fact unreadable that day) and every question still fails, one more
# turn rests only the newest RELEASE_KEEP answers: those topics passed the fact check before.
REST_DAYS = 120
RESTING_MAX = 8
REFUSED_MAX = 4
RELEASE_KEEP = 4
# A voice, video or final-look stop used to cost the whole day, and the same question could take the next day too
# (21 and 22-Dec-2026). Now that question rests and the same run makes another one, up to this many Shorts.
SHORTS_TRIED = 3


class AnswerHold(RuntimeError):
    pass


class ShortStopped(RuntimeError):
    """This question's Short cannot go out (voice, video or final look); another question may."""

    def __init__(self, reason, entry):
        super().__init__(reason)
        self.entry = entry


def flag(name):
    return os.environ.get(name, '').strip().lower() in ('1', 'true', 'yes')


def load_history(path=HISTORY):
    try:
        data = json.loads(Path(path).read_text(encoding='utf-8'))
    except OSError:
        return {'format': 'answer-history-v1', 'published': [], 'refused': []}
    if data.get('format') != 'answer-history-v1' or not isinstance(data.get('published'), list):
        raise AnswerHold('answer_history.json is unreadable; repeats cannot be ruled out')
    data.setdefault('refused', [])
    return data


def save_history(data, path=HISTORY):
    Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')


def _age(item, today):
    try:
        return (today - datetime.strptime(str(item.get('date')), '%Y-%m-%d').date()).days
    except ValueError:
        return 0


def taken(history, today, keep=RESTING_MAX):
    """What may not be answered today: the newest `keep` answers (see RESTING_MAX), plus questions a run refused in
    the last HOLD_DAYS, so one hard question cannot take the Short day after day."""
    answers = [item for item in history['published'] if item.get('kind') != 'story']
    resting = [item for item in answers if _age(item, today) < REST_DAYS][-keep:] if keep else []
    refused = [item for item in history['refused'] if _age(item, today) < HOLD_DAYS][-REFUSED_MAX:]
    return resting + refused


def answered_before(history, today, keep=RESTING_MAX):
    """Answers that no longer rest, one per buyer decision (its newest answer), the longest ago first."""
    rest = taken(history, today, keep)
    newest = {}
    for item in history['published']:
        if item.get('kind') != 'story':
            newest[item.get('intent_key') or item.get('search_phrase')] = item
    for item in rest:
        newest.pop(item.get('intent_key') or item.get('search_phrase'), None)
    return sorted(newest.values(), key=lambda item: str(item.get('date')))


def plan_with_release(client, sheet, bank, history, today, rest, log=print, only=''):
    """The writer's plan for today. When every question tried fails, one more turn with only the newest RELEASE_KEEP
    answers resting (never for a pinned hand-run question). `rest(failed)` rests the questions given up on."""
    from tools.answer_short import write
    try:
        return write.make_plan(client, sheet, bank, taken(history, today), log=log, only=only,
                               earlier=answered_before(history, today))
    except write.WriteHold as error:
        rest(error.failed)
        if only:
            raise
        log(f'   no plan passed; one more turn with only the newest {RELEASE_KEEP} answers resting')
        try:
            return write.make_plan(client, sheet, bank, taken(history, today, RELEASE_KEEP) + list(error.failed),
                                   log=log, earlier=answered_before(history, today, RELEASE_KEEP), turns=1)
        except write.WriteHold as again:
            rest(again.failed)
            raise


def out_today(history, today):
    """True when an answer Short of this date is already on YouTube or Instagram. A second start the same day (a
    hand run, then the 14:30 trigger) must not post a second one."""
    return any(item.get('date') == today.isoformat() and (item.get('youtube') or item.get('instagram'))
               for item in history['published'])


CAPTION_END = 'Plain T-shirts, hoodies, DTF print · 1 piece sample bhi · sale91.com (link in bio)'


def owner_comment(plan):
    """The first comment under the video: the answer in one line, then the question a buyer can reply to."""
    if plan.get('owner_comment'):
        return plan['owner_comment'].strip()
    return plan['lines'][1]['say'].strip() + '\n' + plan['comment_question'].strip()


def instagram_caption(plan):
    """The hook alone on the first line (it is all a viewer sees before "more"), the answer, the question, the shop."""
    if plan.get('ig_caption'):
        return plan['ig_caption'].strip()
    answer = ' '.join(line['say'].strip() for line in plan['lines'][1:3])
    return '\n\n'.join([plan['title_instagram'].strip(), answer, plan['comment_question'].strip() + ' 👇', CAPTION_END])


def topic_for(plan):
    from tools.daily_topic_selection import SelectedTopic
    return SelectedTopic({'topic': plan['title_youtube'], 'buyer_question': plan['search_phrase'],
                          'intent_key': plan['intent_key'], 'lesson': ' '.join(line['say'] for line in plan['lines']),
                          'buyer_decision': owner_comment(plan), 'ig_caption': instagram_caption(plan),
                          'fact_ids': plan['fact_ids'],
                          'evidence': plan['evidence']})


def small_channel_on():
    """Since 24-Dec-2026 the daily Short has no copy on YouTube @sale91_com. The repo variable SALE91_YOUTUBE=on brings it back."""
    return os.environ.get('SALE91_YOUTUBE', '').strip().lower() == 'on'


def publish_check(plan, log=print):
    """A dry run cannot upload, but it can prove every piece of the upload path is there and the logins work."""
    sys.path.insert(0, str(ROOT))
    import daily_short as ds
    topic = topic_for(plan)
    for name in ('upload_to_youtube', 'upload_thumbnail', 'pin_comment', 'add_to_playlist', 'cross_post_to_instagram',
                 'save_ig_upload_record', 'publish_fb_reel', 'post_telegram_channel',
                 'check_past_engagement', 'check_instagram_engagement', 'refresh_instagram_token_if_needed',
                 'get_youtube_service'):
        if not callable(getattr(ds, name, None)):
            raise AnswerHold(f'upload code changed: daily_short.{name} is missing')
    for name in ('TOPIC_HISTORY_FILE', 'SCHEDULE_PUBLISH', 'COVER_META'):
        if not hasattr(ds, name):
            raise AnswerHold(f'upload code changed: daily_short.{name} is missing')
    tags, hashtags = ds.get_topic_tags(topic), ds.get_topic_hashtags(topic)
    ds.campaign_description_line(topic)
    youtube = ds.get_youtube_service()
    log(f"   upload path: code present, {len(tags)} topic tags, {len(hashtags)} hashtags, "
        f"YouTube @sale91_com copy {'ON' if small_channel_on() else 'off'}, YouTube login "
        f"{'OK' if youtube else 'NOT working'}, Instagram token {'set' if os.environ.get('INSTAGRAM_ACCESS_TOKEN') else 'MISSING'}")
    return bool(youtube)


def publish(plan, report, log=print):
    """Each place on its own: one failing never stops the others. Returns what went where."""
    sys.path.insert(0, str(ROOT))
    import daily_short as ds
    from tools.daily_topic_selection import consume_uploaded_topic
    from tools.youtube_status import post_daily_ai_comment
    final, cover = report['final'], report['cover']
    topic = topic_for(plan)
    description = plan['description'].strip() + '\n\n' + plan['comment_question'].strip()
    went = {'youtube': None, 'instagram': None, 'facebook': None, 'telegram': False}
    youtube = ds.get_youtube_service()
    for label, job in (('YouTube numbers', lambda: youtube and ds.check_past_engagement(youtube)),
                       ('Instagram numbers', ds.check_instagram_engagement)):
        try:
            job()
        except Exception as error:
            log(f'   ⚠️ {label} not refreshed ({type(error).__name__})')
    if plan.get('main_youtube'):
        log(f"   YouTube: already booked on MAIN ({plan['main_youtube']}); no second upload")
    elif not small_channel_on():
        log('   YouTube @sale91_com: no copy (SALE91_YOUTUBE is off)')
    elif youtube:
        try:
            video_id, url = ds.upload_to_youtube(youtube, final, plan['title_youtube'], description, plan['tags'], topic=topic)
            if re.fullmatch(r'[A-Za-z0-9_-]{11}', str(video_id)):
                went['youtube'] = video_id
                consume_uploaded_topic(ds.TOPIC_HISTORY_FILE, topic, video_id)
                for label, job in (
                        ('owner comment', lambda: post_daily_ai_comment(
                            youtube, video_id, owner_comment(plan),
                            lambda: ds.pin_comment(youtube, video_id, comment_text=owner_comment(plan)),
                            scheduled=ds.SCHEDULE_PUBLISH)),
                        ('cover', lambda: ds.upload_thumbnail(youtube, video_id, cover)),
                        ('playlist', lambda: ds.add_to_playlist(youtube, video_id, topic))):
                    try:
                        job()
                    except Exception as error:
                        log(f'   ⚠️ YouTube {label} skipped ({type(error).__name__}); upload kept')
        except Exception as error:
            log(f'   ❌ YouTube upload failed ({type(error).__name__}: {str(error)[:160]})')
    else:
        log('   ❌ YouTube login not available')
    try:
        if os.environ.get('INSTAGRAM_ACCESS_TOKEN'):
            ds.refresh_instagram_token_if_needed()
        media = ds.cross_post_to_instagram(final, plan['title_instagram'], description, topic, thumbnail_path=cover)
        if media and not str(media).startswith('test:'):
            went['instagram'] = str(media)
            ds.COVER_META.update({'cover_text': ' '.join(plan['cover']), 'cover_path': 'answer-short-real-frame',
                                  'cover_face': False, 'cover_color': None})
            ds.save_ig_upload_record(media, plan['title_instagram'], topic, cover_meta=ds.COVER_META,
                                     bot_youtube_id=went['youtube'])
    except Exception as error:
        log(f'   ❌ Instagram post failed ({type(error).__name__}: {str(error)[:160]})')
    caption = instagram_caption(plan).replace(' (link in bio)', '')
    try:
        went['facebook'] = ds.publish_fb_reel(final, caption, cover_path=cover) or None
    except Exception as error:
        log(f'   ❌ Facebook reel failed ({type(error).__name__})')
    try:
        went['telegram'] = bool(ds.post_telegram_channel(final, caption))
    except Exception as error:
        log(f'   ⚠️ Telegram post failed ({type(error).__name__})')
    return went


def keep_for_main(plan, report, went, log=print):
    """What tools/selective_main_review.py reads each week to pick one Short for the main channel. Never stops a run."""
    from tools.short_review_archive import save_review_archive
    try:
        folder = Path(report['final']).parent
        look = json.loads((folder / 'review.json').read_text(encoding='utf-8'))
        spoken = ' '.join(line['say'].strip() for line in plan['lines'])
        save_review_archive(video_path=report['final'], thumbnail_path=report['cover'], topic=plan['title_youtube'],
                            youtube_title=plan['title_youtube'], instagram_title=plan['title_instagram'],
                            script_voice=spoken, tts_input=spoken, script_english='', youtube_id=went['youtube'],
                            instagram_id=went['instagram'], test_mode=False,
                            run_flags={'engine': 'answer', 'final_look': {key: look.get(key) for key in ('decision', 'notes')}})
        log('   review archive saved for the main-channel picker')
        return True
    except Exception as error:
        log(f'   ⚠️ review archive not saved ({type(error).__name__}: {str(error)[:120]}); the Short is published')
        return False


def main(log=print):
    from tools import voice_runtime
    from tools.answer_short import demand, facts
    now = datetime.now(IST)
    today = now.date()
    dry = flag('ANSWER_DRY')
    OUT.mkdir(exist_ok=True)
    log(f"🎬 Answer Short — {now:%d %b %Y %H:%M} IST{'  [DRY: nothing is published]' if dry else ''}")
    sheet = facts.build(today.isoformat())
    sheet['normalize'] = voice_runtime.load_normalize_for_tts()
    for note in sheet['notes']:
        log(f'   ⚠️ {note}')
    log(f"   facts: {len(sheet['facts'])} ({sum(key.startswith('rate_') for key in sheet['facts'])} live rates), "
        f"products with real pictures: {len(sheet['visuals'])}")
    bank = demand.load()
    if demand.age_days(bank, now) > BANK_MAX_AGE:
        log(f"   ⚠️ searched questions were last read {bank['updated_on']}; refreshing")
        try:
            bank = demand.refresh()
        except Exception as error:
            log(f'   ⚠️ refresh failed ({error}); using the saved list')
    history = load_history()
    if not dry and not flag('ANSWER_AGAIN') and out_today(history, today):
        log("   today's answer Short is already published; nothing more is posted (ANSWER_AGAIN=1 makes a second one)")
        return 0
    pinned = os.environ.get('ANSWER_PLAN', '').strip() or os.environ.get('ANSWER_QUESTION', '').strip()
    ready = None if pinned else story_for(today, history, log)
    if not ready:
        import anthropic
        client = anthropic.Anthropic()
    for attempt in range(1, SHORTS_TRIED + 1):
        if ready:
            plan, report, entry = ready
            break
        try:
            plan, report, entry = make_short(client, sheet, bank, history, today, dry, log)
            break
        except ShortStopped as stop:
            history['refused'] = (history['refused'] + [{**stop.entry, 'why': str(stop)[:300]}])[-40:]
            if not dry:
                save_history(history)
            if pinned or attempt == SHORTS_TRIED:
                raise AnswerHold(f'{stop}; nothing was published') from stop
            log(f"   \"{stop.entry['search_phrase']}\" stopped ({stop}); making another question's Short")
    if dry:
        publish_check(plan, log=log)
        log(f"   DRY run complete: {report['final']}")
        return 0
    went = publish(plan, report, log=log)
    log(f'   published: {json.dumps(went)}')
    if not (went['youtube'] or went['instagram'] or went['facebook']):
        raise AnswerHold('the video was made and approved but no place took it')
    history['published'].append({**entry, **went, 'seconds': report['seconds'],
                                 **({} if entry.get('kind') == 'story' else {'pictures': [item['key'] for item in report['pictures']]})})
    save_history(history)
    if entry.get('kind') != 'story':
        keep_for_main(plan, report, went, log=log)
    if not went['instagram'] and not went['youtube']:
        raise AnswerHold('Instagram did not take the Short; it is on Facebook')
    log('✅ Answer Short published')
    return 0


def story_for(today, history, log=print):
    """A finished, already approved story Short that waits for today, or None (then an answer Short is made)."""
    from tools.story_short import waiting
    try:
        story = waiting.due(today, history['published'], log=log)
        if not story:
            return None
        ready = waiting.bring(story, OUT, today)
    except Exception as error:
        log(f'   ⚠️ today\'s story Short cannot be used ({type(error).__name__}: {str(error)[:160]}); making an answer Short instead')
        return None
    log(f"   today is a story day: \"{story['title_youtube']}\" ({story['seconds']} s), the approved file")
    return ready


def make_short(client, sheet, bank, history, today, dry, log=print):
    """One finished, approved Short: (plan, report, history entry). ShortStopped = this question cannot go out."""
    from tools.answer_short import render, review, screens, voice, write
    plan_file = os.environ.get('ANSWER_PLAN', '').strip()
    if plan_file:
        plan = json.loads(Path(plan_file).read_text(encoding='utf-8'))
        screens.tidy(plan, sheet)
        problems = write.code_problems(plan, sheet, bank['queries'], taken(history, today))
        if problems:
            raise AnswerHold('the written plan fails the checks: ' + '; '.join(problems))
        plan['model'] = 'written plan'
        plan['evidence'] = {key: sheet['facts'][key] for key in plan['fact_ids']}
    else:
        def rest(failed):
            """Questions no plan passed for are rested like a refused Short, so tomorrow starts with another one."""
            if failed and not dry:
                history['refused'] = (history['refused'] + [{'date': today.isoformat(), **item} for item in failed])[-40:]
                save_history(history)
        plan = plan_with_release(client, sheet, bank, history, today, rest, log=log,
                                 only=os.environ.get('ANSWER_QUESTION', '').strip())
        rest(plan.pop('gave_up_on', None))
    # Website screens are taken before any money is spent on the voice; a screen that fails only loses its line.
    sheet['screen_files'] = screens.capture(plan, sheet, OUT / 'screens', log=log)
    (OUT / 'plan.json').write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding='utf-8')
    log(f"   question: \"{plan['search_phrase']}\"")
    for line in plan['lines']:
        log(f"      {line['say']}")
    key = os.environ.get('ELEVENLABS_API_KEY', '').strip()
    if not key:
        raise AnswerHold('no ElevenLabs key: the voice cannot be made')
    entry = {'date': today.isoformat(), 'search_phrase': plan['search_phrase'], 'intent_key': plan['intent_key'],
             'title': plan['title_youtube'], 'fact_ids': plan['fact_ids'], 'also_matches': plan.get('also_matches') or [],
             'screens': sorted(sheet['screen_files'])}
    try:
        spoken = voice.speak(plan, OUT, key, sheet['normalize'])
        log(f"   voice: {spoken['duration']:.1f} s on {spoken['model_id']}, every word timed")
        slug = re.sub(r'[^a-z0-9]+', '-', plan['search_phrase'].lower()).strip('-')[:60]
        # Pictures of the last 12 published Shorts, oldest first: the render shows the least recently used ones first.
        recent = [key for item in history['published'][-12:] for key in item.get('pictures') or []]
        report = render.render(plan, sheet, spoken, OUT, OUT / f'{today.isoformat()}-{slug}.mp4', recent=recent)
        log(f"   video: {report['seconds']} s, {sum(item['kind'] == 'video' for item in report['pictures'])} real clips + "
            f"{sum(item['kind'] == 'photo' for item in report['pictures'])} real photos + "
            f"{sum(item['kind'] == 'screen' for item in report['pictures'])} website screens, music {'on' if report['music'] else 'OFF'}")
        model = plan['model'] if plan['model'].startswith('claude-') else write.pick_model(client)
        verdict = review.check(client, model, plan, report, spoken, OUT)
    except (voice.VoiceHold, render.RenderHold, review.ReviewHold) as error:
        raise ShortStopped(f'{type(error).__name__}: {error}', entry) from error
    log(f"   final look: {verdict['decision']} — {verdict['notes']}")
    for problem in verdict['problems']:
        log(f'      - {problem}')
    if verdict['decision'] != 'approve':
        raise ShortStopped('review: rejected by the final look: ' + '; '.join(map(str, verdict['problems'])), entry)
    return plan, report, entry


if __name__ == '__main__':
    from tools import content_watch
    try:
        code = main()
    except BaseException as error:
        content_watch.record_run(error)
        raise
    content_watch.record_run(None)
    sys.exit(code)
