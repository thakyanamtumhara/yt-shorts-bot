"""Puts the recorded lines of a story Short at their seconds in the scene, and times every caption word.

A line: {"who": "bhai", "take": "e1_voice1", "turn": 0, "at": 1.2, "tempo": 1.0, "say": "Hatt patle! Aaj ka order mera hai!"}
`at` = the second of the scene at which its first word is heard. `say` = the caption, one written word for each spoken
word; "180.~3" is one written word for three spoken ones (एक सौ अस्सी).
A phrase of a turn: "words": [first, last + 1]. "until" = the second its last word ends on the moving mouth; the phrase is
made a little faster or slower to fit (never more than TEMPO allows, so it still sounds like a person).
"""

import json
from pathlib import Path
import re
import subprocess

LEAD, TAIL = 0.05, 0.12
TEMPO = (0.9, 1.22)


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
    return [tuple(word) for word in words if re.search(r'[\w\u0900-\u097F]', word[0])], segment


def written(say):
    """[(caption word, how many spoken words it stands for)]"""
    out = []
    for token in say.split():
        text, _, count = token.partition('~')
        out.append((text, int(count or 1)))
    return out


def lay(lines, folder, out):
    """Writes `out` (wav, the scene's timeline) and returns the captions."""
    folder, takes, given, filters, captions = Path(folder), {}, [], [], []
    for number, line in enumerate(lines):
        take = takes.setdefault(line['take'], json.loads((folder / f"{line['take']}.json").read_text()))
        words, segment = spoken_words(take, line['turn'])
        every, (low, high) = words, line.get('words') or (0, len(words))
        words = words[low:high]
        shown = written(line['say'])
        if sum(count for _, count in shown) != len(words):
            raise ValueError(f"line {number + 1}: {len(words)} spoken words {[word[0] for word in words]} but the caption stands for {sum(count for _, count in shown)}")
        tempo = float(line.get('tempo', 1.0))
        if line.get('until'):
            tempo = min(TEMPO[1], max(TEMPO[0], (words[-1][2] - words[0][1]) / (line['until'] - line['at'])))
        # A phrase never takes a piece of its neighbour's word.
        floor = every[low - 1][2] if low else segment['start_time_seconds']
        roof = every[high][1] if high < len(every) else segment['end_time_seconds']
        begin = max(floor, words[0][1] - float(line.get('before', LEAD)))
        finish = min(roof, words[-1][2] + float(line.get('after', TAIL)) + 0.25)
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
