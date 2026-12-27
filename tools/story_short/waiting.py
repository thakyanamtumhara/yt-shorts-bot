"""Finished story Shorts that wait for their day.

    story_queue/<id>.json: {"format": "story-short-v1", "id", "day": "2026-12-26", "approved_sha256", "video_url", "cover_url",
    "cover_sha256", "seconds", "title_youtube", "title_instagram", "description", "tags", "cover": [...], "comment_question",
    "owner_comment", "ig_caption", "search_phrase", "intent_key", "lines": [{"say"}], "fact_ids": [],
    "main_youtube": its video id when it is already booked on MAIN (then the run makes no second YouTube upload),
    "series": only on a file that is not a Godam Ke Kisse story, e.g. "free-designs" (then the Monday report keeps it apart)}

On its day the daily run posts the story in place of an answer Short, through the same upload code. The file that goes out
is byte for byte the file that was watched and approved: `approved_sha256` is checked after the download. A story that
cannot be used that day stays here untouched and the run makes an answer Short instead.
"""

from datetime import date
import hashlib
import json
from pathlib import Path
import re

from PIL import Image
import requests

ROOT = Path(__file__).resolve().parents[2]
QUEUE = ROOT / 'story_queue'
LATE_DAYS = 3
YOUTUBE_COVER_MAX = 2_000_000
HOME = 'https://www.bulkplaintshirt.com/p/'
NEEDED = ('id', 'day', 'approved_sha256', 'video_url', 'cover_url', 'cover_sha256', 'seconds', 'title_youtube', 'title_instagram', 'description',
          'tags', 'cover', 'comment_question', 'owner_comment', 'ig_caption', 'search_phrase', 'intent_key', 'lines', 'fact_ids')


class StoryHold(RuntimeError):
    pass


def read(path):
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    missing = [name for name in NEEDED if data.get(name) in (None, '', []) and name != 'fact_ids']
    if data.get('format') != 'story-short-v1' or missing:
        raise StoryHold(f"{Path(path).name}: not a finished story ({', '.join(missing) or 'format'})")
    if not re.fullmatch(r'\d{4}-\d\d-\d\d', data['day']) or not re.fullmatch(r'[0-9a-f]{64}', data['approved_sha256']):
        raise StoryHold(f'{Path(path).name}: day or fingerprint is not written correctly')
    if not (data['video_url'].startswith(HOME) and data['cover_url'].startswith(HOME)):
        raise StoryHold(f'{Path(path).name}: the files must be on our own website')
    if 'main_youtube' in data and not re.fullmatch(r'[A-Za-z0-9_-]{11}', str(data['main_youtube'])):
        raise StoryHold(f'{Path(path).name}: main_youtube is not a video id')
    if 'fact_ids' not in data:
        raise StoryHold(f'{Path(path).name}: fact_ids is missing (an empty list is fine)')
    if 'series' in data and not re.fullmatch(r'[a-z][a-z0-9-]{2,30}', str(data['series'])):
        raise StoryHold(f'{Path(path).name}: series is not a short name')
    if len(data['title_youtube']) > 100:
        raise StoryHold(f'{Path(path).name}: the YouTube title is over 100 characters')
    return data


def due(today, published, folder=QUEUE, log=print):
    """Today's story, or one that missed its day by up to LATE_DAYS (a failed run), the older first; or None.
    One that already went out never goes again."""
    ready = []
    gone = {item.get('story') for item in published if item.get('story')}
    for path in sorted(Path(folder).glob('*.json')):
        try:
            story = read(path)
        except (StoryHold, ValueError) as error:
            log(f'   ⚠️ story queue: {error}')
            continue
        if 0 <= (today - date.fromisoformat(story['day'])).days <= LATE_DAYS and story['id'] not in gone:
            ready.append(story)
    return min(ready, key=lambda story: story['day']) if ready else None


def fetch(url, sha256, out):
    reply = requests.get(url, timeout=300)
    reply.raise_for_status()
    if hashlib.sha256(reply.content).hexdigest() != sha256:
        raise StoryHold(f'{url.rsplit("/", 1)[-1]} is not the approved file')
    Path(out).write_bytes(reply.content)
    return str(out)


def small_cover(cover):
    """YouTube refuses a cover over 2 MB. The uploader takes <name>_youtube.png when it is there."""
    cover = Path(cover)
    if cover.stat().st_size <= YOUTUBE_COVER_MAX:
        return None
    image, out = Image.open(cover).convert('RGB'), cover.with_name(cover.stem + '_youtube.png')
    for wide in (720, 640, 540):
        image.resize((wide, round(image.height * wide / image.width)), Image.LANCZOS).save(out, optimize=True)
        if out.stat().st_size <= YOUTUBE_COVER_MAX:
            break
    return str(out)


def bring(story, folder, today=None):
    """(plan, report, history entry) in the shape the daily publisher takes. The history keeps the day it really goes out."""
    folder = Path(folder)
    final = fetch(story['video_url'], story['approved_sha256'], folder / f"{story['day']}-{story['id']}.mp4")
    cover = fetch(story['cover_url'], story['cover_sha256'], folder / f"{story['day']}-{story['id']}-cover.png")
    small_cover(cover)
    plan = {**story, 'evidence': {}}
    report = {'final': final, 'cover': cover, 'seconds': story['seconds'], 'pictures': []}
    entry = {'date': today.isoformat() if today else story['day'], 'kind': 'story', 'story': story['id'], 'search_phrase': story['search_phrase'],
             'intent_key': story['intent_key'], 'title': story['title_youtube'], 'fact_ids': story['fact_ids'],
             **{name: story[name] for name in ('main_youtube', 'series') if story.get(name)}}
    return plan, report, entry
