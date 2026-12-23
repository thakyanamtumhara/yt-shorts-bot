"""Puts the recorded lines of a story Short at their seconds in the scene, and times every caption word.

A line: {"who": "bhai", "take": "e1_voice1", "turn": 0, "at": 1.2, "tempo": 1.0, "say": "Hatt patle! Aaj ka order mera hai!"}
`at` = the second of the scene at which its first word is heard. `say` = the caption, one written word for each spoken
word; "180.~3" is one written word for three spoken ones (एक सौ अस्सी).
A phrase of a turn: "words": [first, last + 1]. "until" = the second its last word ends on the moving mouth; the phrase is
made a little faster or slower to fit (never more than TEMPO allows, so it still sounds like a person).
"""

import array
from difflib import SequenceMatcher
import json
from pathlib import Path
import re
import subprocess
import unicodedata

LEAD, TAIL = 0.05, 0.12
# Faster than this the hard consonants go soft: at 1.22 "ghatiya" was heard as "ghadiya" (Ketu, 23-Dec-2026).
TEMPO = (0.95, 1.12)


def spoken_words(take, turn):
    """[(word, start, end)] of one turn, stage directions left out, in the recording's own seconds."""
    segment = next(item for item in take['segments'] if item['dialogue_input_index'] == turn)
    marks = take['alignment']
    words, current, inside = [], None, False
    for index in range(segment['character_start_index'], segment['character_end_index']):
        char = marks['characters'][index]
        start, end = marks['character_start_times_seconds'][index], marks['character_end_times_seconds'][index]
        if char == '[':
            inside = True
        if inside or char.isspace():
            if current:
                words.append(current)
                current = None
            inside = inside and char != ']'
            continue
        if current is None:
            current = [char, start, end]
        else:
            current[0] += char
            if re.match(r'[\w\u0900-\u097F]', char):
                current[2] = end
    if current:
        words.append(current)
    words = [tuple(word) for word in words if re.search(r'[\w\u0900-\u097F]', word[0])]
    return [(word, *take.get('heard', {}).get((turn, place), (start, end))) for place, (word, start, end) in enumerate(words)], segment


def plain(word):
    """A word as it sounds, for comparing: small letters, no signs, one spelling of the Hindi dots."""
    word = unicodedata.normalize('NFD', word.lower()).replace('\u093c', '').replace('\u0901', '\u0902')
    return re.sub(r'[^\w\u0900-\u097F]', '', word)


def open_take(folder, name):
    """A recording with its word times. The voice tool's own times drift (up to 0.6 s inside one take), so when the
    transcriber's file is beside it (<name>-heard.json) the times come from there; a word it wrote another way
    ("100" for सौ) moves with its neighbours."""
    take = json.loads((Path(folder) / f'{name}.json').read_text())
    beside = Path(folder) / f'{name}-heard.json'
    if not beside.exists():
        return take
    said = [(item['dialogue_input_index'], place, *word) for item in take['segments']
            for place, word in enumerate(spoken_words(take, item['dialogue_input_index'])[0])]
    listened = [word for word in json.loads(beside.read_text())['words'] if word['type'] == 'word']
    like = [[SequenceMatcher(None, plain(word[2]), plain(other['text'])).ratio() for other in listened] for word in said]
    best = [[0.0] * (len(listened) + 1) for _ in range(len(said) + 1)]
    for i in range(len(said) - 1, -1, -1):
        for j in range(len(listened) - 1, -1, -1):
            same = like[i][j] + best[i + 1][j + 1] if like[i][j] >= 0.6 and abs(said[i][3] - listened[j]['start']) < 1.5 else 0
            best[i][j] = max(best[i + 1][j], best[i][j + 1], same)
    pairs, i, j = {}, 0, 0
    while i < len(said) and j < len(listened):
        if like[i][j] >= 0.6 and abs(said[i][3] - listened[j]['start']) < 1.5 and best[i][j] == like[i][j] + best[i + 1][j + 1]:
            pairs[i] = j
            i, j = i + 1, j + 1
        elif best[i][j] == best[i + 1][j]:
            i += 1
        else:
            j += 1
    if len(pairs) < len(said) * 0.6:
        raise ValueError(f'{beside.name} does not belong to {name}: only {len(pairs)} of {len(said)} words match')
    take['heard'] = {}
    for i, (turn, place, _, start, end) in enumerate(said):
        if i in pairs:
            take['heard'][turn, place] = (listened[pairs[i]]['start'], listened[pairs[i]]['end'])
        else:
            near = min(pairs, key=lambda k: abs(k - i))
            move = listened[pairs[near]]['start'] - said[near][3]
            take['heard'][turn, place] = (start + move, end + move)
    return take


def written(say):
    """[(caption word, how many spoken words it stands for)]"""
    out = []
    for token in say.split():
        text, _, count = token.partition('~')
        out.append((text, int(count or 1)))
    return out


STEP = 0.02


def loudness(sound):
    """How loud each 20 ms of a sound file is."""
    raw = subprocess.run(['ffmpeg', '-v', 'error', '-i', str(sound), '-ac', '1', '-ar', '8000', '-f', 's16le', '-'],
                         capture_output=True, check=True).stdout
    samples, size = array.array('h', raw[:len(raw) // 2 * 2]), int(8000 * STEP)
    return [(sum(v * v for v in samples[i:i + size]) / size) ** 0.5 for i in range(0, len(samples) - size + 1, size)]


def heard(start, end, floor, roof, loud, reach=0.14):
    """A phrase's exact edges: up to `reach` further out while the voice still sounds, and no silence at its end."""
    if not loud:
        return start, end
    first, last = int(round(start / STEP)), min(int(round(end / STEP)), len(loud)) - 1
    quiet, far = max(loud[first:last + 1] or [0]) * 0.04, round(reach / STEP)
    low, high = max(first - far, int(round(floor / STEP)), 0), min(last + far, int(min(round(roof / STEP), len(loud)) if roof < 1e6 else len(loud)) - 1)
    while last > first and loud[last] < quiet:
        last, high = last - 1, last - 1
    while first > low and loud[first - 1] >= quiet:
        first -= 1
    while last < high and loud[last + 1] >= quiet:
        last += 1
    return round(first * STEP, 3), round((last + 1) * STEP, 3)


def neighbours(take, turn):
    """(end of the word spoken before this turn, start of the word spoken after it)"""
    order = [item['dialogue_input_index'] for item in take['segments']]
    place = order.index(turn)
    earlier = [word for other in order[:place] for word in spoken_words(take, other)[0]]
    later = [word for other in order[place + 1:] for word in spoken_words(take, other)[0]]
    return (earlier[-1][2] if earlier else 0.0), (later[0][1] if later else float('inf'))


def next_sound(end, roof, loud, quiet=60):
    """Where the next word's sound begins, so that a phrase's soft tail does not carry a piece of it."""
    index = int(end / STEP)
    while index < len(loud) and index * STEP < roof and loud[index] > quiet:
        index += 1
    while index < len(loud) and index * STEP < roof and loud[index] <= quiet:
        index += 1
    return min(roof, index * STEP) if index < len(loud) else roof


def lay(lines, folder, out):
    """Writes `out` (wav, the scene's timeline) and returns the captions."""
    folder, takes, sounds, given, filters, captions = Path(folder), {}, {}, [], [], []
    for number, line in enumerate(lines):
        take = takes.get(line['take']) or takes.setdefault(line['take'], open_take(folder, line['take']))
        words, segment = spoken_words(take, line['turn'])
        every, (low, high) = words, line.get('words') or (0, len(words))
        words = words[low:high]
        shown = written(line['say'])
        if sum(count for _, count in shown) != len(words):
            raise ValueError(f"line {number + 1}: {len(words)} spoken words {[word[0] for word in words]} but the caption stands for {sum(count for _, count in shown)}")
        # A phrase never takes a piece of its neighbour's word.
        floor, roof = neighbours(take, line['turn'])
        floor = every[low - 1][2] if low else floor
        roof = every[high][1] if high < len(every) else roof
        sound = folder / f"{line['take']}.mp3"
        if line['take'] not in sounds:
            sounds[line['take']] = loudness(sound) if sound.exists() else []
        start, end = heard(words[0][1], words[-1][2], floor, roof, sounds[line['take']])
        words = [(word, start if n == 0 else first, end if n == len(words) - 1 else last) for n, (word, first, last) in enumerate(words)]
        tempo = float(line.get('tempo', 1.0))
        if line.get('until'):
            tempo = min(TEMPO[1], max(TEMPO[0], (words[-1][2] - words[0][1]) / (line['until'] - line['at'])))
        begin = max(floor, words[0][1] - float(line.get('before', LEAD)))
        finish = min(next_sound(end, roof, sounds[line['take']]), end + float(line.get('after', TAIL)) + 0.25)
        at = line['at'] - (words[0][1] - begin) / tempo
        if at < 0:
            begin, at = begin - at * tempo, 0.0
        length = (finish - begin) / tempo
        given += ['-i', str(folder / f"{line['take']}.mp3")]
        filters.append(f"[{number}:a]atrim={begin:.3f}:{finish:.3f},asetpts=PTS-STARTPTS,atempo={tempo:.4f},aresample=48000,"
                       f"aformat=channel_layouts=stereo,highpass=f=70,afade=t=in:d=0.02,afade=t=out:st={max(0, length - 0.1):.3f}:d=0.1,"
                       f"volume={line.get('db', 0)}dB,adelay={int(at * 1000)}:all=1[v{number}]")
        timed, spot = [], 0
        for text, count in shown:
            group = words[spot:spot + count]
            spot += count
            timed.append({'text': text, 'start': round(line['at'] + (group[0][1] - words[0][1]) / tempo, 3),
                          'end': round(line['at'] + (group[-1][2] - words[0][1]) / tempo, 3)})
        captions.append({'who': line['who'], 'y': line.get('y'), 'start': timed[0]['start'], 'end': timed[-1]['end'], 'words': timed})
    names = ''.join(f'[v{number}]' for number in range(len(lines)))
    subprocess.run(['ffmpeg', '-v', 'error', '-y', *given, '-filter_complex', ';'.join(filters) + ';' + names +
                    f'amix=inputs={len(lines)}:duration=longest:normalize=0,acompressor=threshold=-18dB:ratio=2.5:attack=8:release=120:makeup=2[a]',
                    '-map', '[a]', '-c:a', 'pcm_s16le', str(out)], check=True)
    return captions
