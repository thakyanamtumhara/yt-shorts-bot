"""Every Monday, one Telegram to the owner: do the story Shorts beat the normal ones, and how many are waiting.

This repository and its run logs are public, so no number is printed or saved here: the figures go only to the Telegram.
A Short counts when it is 3 to 30 days old. The two kinds went out in the same slot on the same accounts, so the
middle value of each kind is a fair comparison once a kind has four of them.
"""

from datetime import date, datetime, timedelta, timezone
import json
import os
from pathlib import Path
import statistics
import sys

import requests

from tools.story_short import waiting

ROOT = Path(__file__).resolve().parents[2]
IST = timezone(timedelta(hours=5, minutes=30))
YOUNGEST, OLDEST, ENOUGH = 3, 30, 4
GRAPH = 'https://graph.facebook.com/v24.0/'
METRICS = 'views,likes,comments,shares,saved'


def counted(published, today):
    """The Shorts old enough to have settled, new enough to compare."""
    out = []
    for item in published:
        try:
            age = (today - date.fromisoformat(item['date'])).days
        except (KeyError, ValueError):
            continue
        if YOUNGEST <= age <= OLDEST:
            out.append({**item, 'kind': 'answer' if item.get('kind') != 'story' else item.get('series') or 'story'})
    return out


def youtube_numbers(ids):
    login = json.loads(os.environ['YOUTUBE_TOKEN_JSON'])
    reply = requests.post('https://oauth2.googleapis.com/token', timeout=30, data={
        'client_id': login['client_id'], 'client_secret': login['client_secret'],
        'refresh_token': login['refresh_token'], 'grant_type': 'refresh_token'})
    reply.raise_for_status()
    head, out = {'Authorization': 'Bearer ' + reply.json()['access_token']}, {}
    for start in range(0, len(ids), 50):
        reply = requests.get('https://www.googleapis.com/youtube/v3/videos', headers=head, timeout=30,
                             params={'part': 'statistics', 'id': ','.join(ids[start:start + 50])})
        reply.raise_for_status()
        for item in reply.json().get('items', []):
            stats = item['statistics']
            out[item['id']] = {'views': int(stats.get('viewCount', 0)), 'likes': int(stats.get('likeCount', 0)),
                               'comments': int(stats.get('commentCount', 0))}
    return out


def instagram_numbers(ids):
    out, token = {}, os.environ['INSTAGRAM_ACCESS_TOKEN']
    for media in ids:
        reply = requests.get(f'{GRAPH}{media}/insights', timeout=30, params={'metric': METRICS, 'access_token': token})
        if reply.ok:
            out[media] = {item['name']: int(item['values'][0]['value']) for item in reply.json().get('data', [])}
    return out


def middle(rows, name):
    values = [row[name] for row in rows if name in row]
    return round(statistics.median(values)) if values else None


def lines_for(shorts, numbers, key, place, names):
    text = []
    others = sorted({item['kind'] for item in shorts} - {'story', 'answer'})
    for kind, label in [('story', 'Stories'), ('answer', 'Normal')] + [(name, name.replace('-', ' ').capitalize()) for name in others]:
        rows = [numbers[item[key]] for item in shorts if item['kind'] == kind and item.get(key) in numbers]
        said = ', '.join(f'{middle(rows, name):,} {name}' for name in names if middle(rows, name) is not None)
        text.append(f'{place} · {label} ({len(rows)}): {said or "none yet"}')
    return text


def message(shorts, youtube, instagram, stories, today):
    ahead = sorted((story['day'], story['title_instagram']) for story in stories
                   if story['day'] >= today.isoformat() and not story.get('series'))
    told = sum(item['kind'] == 'story' for item in shorts)
    text = ['🎭 Godam Ke Kisse, last 30 days (middle Short of each kind):']
    names = ('views', 'likes', 'comments')
    text += [line for line in lines_for(shorts, youtube, 'youtube', 'YouTube @sale91_com', names) if ' (0): ' not in line]
    text += [line for line in lines_for(shorts, youtube, 'main_youtube', 'Main YouTube', names) if '· Normal (' not in line]
    text += lines_for(shorts, instagram, 'instagram', 'Instagram', ('views', 'likes', 'comments', 'shares', 'saved'))
    if told < ENOUGH:
        text.append(f'Only {told} stories counted so far; {ENOUGH} are needed to judge.')
    if ahead:
        text.append(f'Waiting: {len(ahead)}. Next: {date.fromisoformat(ahead[0][0]):%a %d %b}, {ahead[0][1]}')
    else:
        text.append('No story is waiting. To make more, open Claude and say: make the next Godam Ke Kisse stories.')
    return '\n'.join(text)


def send(text):
    reply = requests.post(f"https://api.telegram.org/bot{os.environ['TELEGRAM_BOT_TOKEN']}/sendMessage", timeout=30,
                          data={'chat_id': os.environ['TELEGRAM_ALERT_CHAT_ID'], 'text': text})
    if not reply.ok:
        raise RuntimeError(f'Telegram answered {reply.status_code}')


def main():
    today = datetime.now(IST).date()
    published = json.loads((ROOT / 'answer_history.json').read_text(encoding='utf-8'))['published']
    shorts = counted(published, today)
    if not shorts:
        raise RuntimeError('no published Short to count; the history file may be broken')
    on_youtube = [item[key] for item in shorts for key in ('youtube', 'main_youtube') if item.get(key)]
    youtube = youtube_numbers(on_youtube) if on_youtube else {}
    instagram = instagram_numbers([item['instagram'] for item in shorts if item.get('instagram')])
    if (on_youtube and not youtube) or not instagram:
        raise RuntimeError('YouTube or Instagram gave no numbers')
    send(message(shorts, youtube, instagram, [waiting.read(path) for path in waiting.QUEUE.glob('*.json')], today))
    print(f'sent; {len(shorts)} Shorts counted')
    return 0


if __name__ == '__main__':
    sys.exit(main())
