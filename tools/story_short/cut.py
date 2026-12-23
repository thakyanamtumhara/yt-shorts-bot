"""Finishes a story Short: the scene, its captions, the cover, the badge and the closing question, as one 9:16 file.

    python -m tools.story_short.cut episode.json scene.mp4 out.mp4

episode.json: {"cover": {"image", "lines": [...]}, "speakers": {"bhai": {"colour": "#..."}}, "question": "...",
"lines": [see dub.py] or "captions": [{"who", "text", "start", "end"}], "tags": [{"text", "x", "y", "start", "end", "colour"}],
"scene_mute": [[start, end]], "hold": seconds, "zooms": [see zoomed], "inks": [see inked], "question_y", "music": {"file", "db", "from"} or a list of them with "at", "trim": [start, end], "sounds": [{"file", "at", "db"}]}
Caption times are the scene's own seconds. A caption shows up to three words at a time; the speaker's colour marks the
word being said. Every caption sits above the buttons of YouTube and Instagram and never on the top badge.
"""

import json
from pathlib import Path
import subprocess
import sys

from PIL import Image, ImageDraw, ImageFilter

from tools.answer_short.render import (BADGE_XY, BLACK, FPS, H, W, WHITE, badge_image, fit, font, text_size, with_alpha)

COVER_HOLD = 0.5
CAPTION_Y, CAPTION_W, CAPTION_SIZE, STROKE = 1390, 900, 84, 9
WORDS = 3
QUESTION_FADE = 0.25


def colour(value):
    value = value.lstrip('#')
    return tuple(int(value[index:index + 2], 16) for index in (0, 2, 4)) + (255,)


def probe(path):
    out = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration:stream=codec_type', '-of', 'json', str(path)],
                         capture_output=True, text=True, check=True).stdout
    data = json.loads(out)
    return float(data['format']['duration']), any(item['codec_type'] == 'audio' for item in data['streams'])


def words_image(words, active, tint):
    size = CAPTION_SIZE
    while True:
        face = font(size)
        gap = int(size * 0.28)
        boxes = [text_size(ImageDraw.Draw(Image.new('RGBA', (8, 8))), word, face, STROKE) for word in words]
        total = sum(box[0] for box in boxes) + gap * (len(words) - 1)
        if total <= CAPTION_W or size <= 50:
            break
        size -= 4
    height = int(size * 1.7)
    image = Image.new('RGBA', (total + 60, height + 40), (0, 0, 0, 0))
    shadow = Image.new('RGBA', image.size, (0, 0, 0, 0))
    spots, x = [], 30
    for word, (width, _, box) in zip(words, boxes):
        spots.append((word, x - box[0]))
        x += width + gap
    for word, left in spots:
        ImageDraw.Draw(shadow).text((left, 24), word, font=face, fill=(0, 0, 0, 170), stroke_width=STROKE, stroke_fill=(0, 0, 0, 170))
    image.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(8)))
    draw = ImageDraw.Draw(image)
    for index, (word, left) in enumerate(spots):
        draw.text((left, 16), word, font=face, fill=tint if index == active else WHITE, stroke_width=STROKE, stroke_fill=BLACK)
    return image


def chunks(words):
    """Up to WORDS words a time, a new group after punctuation, never one short word left alone at the end."""
    groups, current = [], []
    for word in words:
        current.append(word)
        if len(current) == WORDS or word['text'][-1] in '.!?,…':
            groups.append(current)
            current = []
    if current:
        groups.append(current)
    joined = []
    for group in groups:
        if joined and len(group) == 1 and len(joined[-1]) < WORDS and joined[-1][-1]['text'][-1] not in '.!?…':
            joined[-1].extend(group)
        elif joined and len(group) == 1 and len(joined[-1]) == WORDS and joined[-1][-1]['text'][-1] not in '.!?…':
            joined.append([joined[-1].pop()] + group)
        else:
            joined.append(group)
    return joined


def timed_words(caption):
    """A caption's words with times: its own ("words") when known, else shared out by length."""
    if caption.get('words'):
        return caption['words']
    texts = caption['text'].split()
    weights = [len(text) + 1.5 for text in texts]
    span, at, out = caption['end'] - caption['start'], caption['start'], []
    for text, weight in zip(texts, weights):
        length = span * weight / sum(weights)
        out.append({'text': text, 'start': at, 'end': at + length})
        at += length
    return out


def caption_states(captions, speakers):
    states = []
    for number, caption in enumerate(captions):
        tint = colour(speakers[caption['who']]['colour'])
        limit = captions[number + 1]['start'] if number + 1 < len(captions) else caption['end'] + 0.35
        for group in chunks(timed_words(caption)):
            texts = [word['text'].rstrip(',') for word in group]
            for index, word in enumerate(group):
                end = group[index + 1]['start'] if index + 1 < len(group) else min(word['end'] + 0.3, max(limit, word['end']))
                states.append([word['start'], end, words_image(texts, index, tint), caption.get('y') or CAPTION_Y])
    for current, following in zip(states, states[1:]):
        current[1] = min(current[1], following[0]) if following[0] > current[0] else current[1]
    return states


def cover_image(base, lines, badge):
    """The picture stays clean: 2 to 4 big words at the top, inside the part every grid shows (the middle 4:5)."""
    image = base.convert('RGB').resize((W, round(base.height * W / base.width)), Image.LANCZOS)
    top = max(0, (image.height - H) // 2)
    image = image.crop((0, top, W, top + H)).convert('RGBA')
    shade = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(shade)
    for y in range(0, 900):
        draw.line((0, y, W, y), fill=(0, 0, 0, int(150 * (1 - y / 900))))
    image = Image.alpha_composite(image, shade)
    draw = ImageDraw.Draw(image)
    y = 330
    for text, tint in lines:
        face, width, height, box = fit(text, 960, 230, 90, stroke=12)
        draw.text(((W - width) // 2 - box[0], y - box[1]), text, font=face, fill=colour(tint), stroke_width=12, stroke_fill=BLACK)
        y += height + 34
    image.paste(badge, BADGE_XY, badge)
    return image.convert('RGB')


def question_image(text, small='Comment mein likho'):
    face, width, height, box = fit(text, 860, 92, 52, stroke=0)
    low, low_w, low_h, low_box = fit(small, 700, 46, 34, 'SemiBold')
    wide = max(width, low_w) + 110
    image = Image.new('RGBA', (wide, height + low_h + 120), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((0, 0, wide - 1, image.height - 1), radius=46, fill=(255, 214, 10, 255))
    draw.text(((wide - width) // 2 - box[0], 38 - box[1]), text, font=face, fill=(20, 14, 34, 255))
    draw.text(((wide - low_w) // 2 - low_box[0], 38 + height + 30 - low_box[1]), small, font=low, fill=(70, 56, 0, 255))
    return image


def tag_image(text, tint, size=66):
    """A small name plate that pops up beside a character: "180 GSM"."""
    face, width, height, box = fit(text, 460, size, min(size, 40))
    image = Image.new('RGBA', (width + 60, height + 44), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((0, 0, image.width - 1, image.height - 1), radius=24, fill=(12, 10, 22, 225), outline=colour(tint), width=5)
    draw.text((30 - box[0], 22 - box[1]), text, font=face, fill=colour(tint))
    return image


def pop(layer, age):
    """A quick grow with a small overshoot: 0.18 s."""
    scale = min(1.0, 0.35 + age / 0.12 * 0.75) if age < 0.12 else 1.1 - 0.1 * min(1.0, (age - 0.12) / 0.08)
    return layer if abs(scale - 1) < 0.01 else layer.resize((max(1, int(layer.width * scale)), max(1, int(layer.height * scale))), Image.LANCZOS)


def inked(image, at, inks):
    """"inks": [{"text", "size", "angle", "colour", "keys": [[second, x, y], ...]}]: a letter written on a thing in the
    scene; it follows the keys and is there only from the first key to the last."""
    for ink in inks:
        keys = ink['keys']
        if not keys[0][0] <= at < keys[-1][0]:
            continue
        x, y = next(((a[1] + (b[1] - a[1]) * (at - a[0]) / (b[0] - a[0]), a[2] + (b[2] - a[2]) * (at - a[0]) / (b[0] - a[0]))
                     for a, b in zip(keys, keys[1:]) if a[0] <= at < b[0]))
        size = ink['size']
        layer = Image.new('RGBA', (size * 2, size * 2), (0, 0, 0, 0))
        ImageDraw.Draw(layer).text((size, size), ink['text'], font=font(size), anchor='mm', fill=colour(ink['colour'])[:3] + (225,))
        layer = layer.rotate(-ink.get('angle', 0), Image.BICUBIC).filter(ImageFilter.GaussianBlur(ink.get('soft', 1.2)))
        image.alpha_composite(layer, (int(x - size), int(y - size)))


def zoomed(picture, at, zooms):
    """"zooms": [{"start", "end", "x", "y", "from", "to"}]: a slow push in on a point (0-1) of a shot that is too wide."""
    for zoom in zooms:
        if zoom['start'] <= at < zoom['end']:
            done = (at - zoom['start']) / (zoom['end'] - zoom['start'])
            scale = zoom.get('from', 1.0) + (zoom.get('to', 1.0) - zoom.get('from', 1.0)) * done
            wide, high = W / scale, H / scale
            left, top = min(max(zoom['x'] * W - wide / 2, 0), W - wide), min(max(zoom['y'] * H - high / 2, 0), H - high)
            return picture.resize((W, H), Image.LANCZOS, box=(left, top, left + wide, top + high))
    return picture


def finish(episode, scene, out, folder=None):
    folder = Path(folder or Path(scene).parent)
    voices = None
    if episode.get('lines'):
        from tools.story_short.dub import lay
        voices = Path(out).with_suffix('.voices.wav')
        episode = {**episode, 'captions': lay(episode['lines'], folder, voices)}
    length, sound = probe(scene)
    first, last = (episode.get('trim') or [0, length])
    last = min(last, length)
    # "hold": the last picture stays a moment longer, so the question can be read.
    body = last - first + float(episode.get('hold', 0))
    total = COVER_HOLD + body
    frames = round(total * FPS)
    badge = badge_image()
    base = Image.open(folder / episode['cover']['image']).convert('RGB')
    if episode['cover'].get('close'):
        # [x, y, scale]: go closer to the faces.
        x, y, scale = episode['cover']['close']
        wide, high = base.width / scale, base.height / scale
        left, top = min(max(x * base.width - wide / 2, 0), base.width - wide), min(max(y * base.height - high / 2, 0), base.height - high)
        base = base.resize((W, round(W * base.height / base.width)), Image.LANCZOS, box=(left, top, left + wide, top + high))
    cover = cover_image(base, episode['cover']['lines'], badge)
    cover_path = Path(out).with_name(Path(out).stem + '-cover.png')
    cover.save(cover_path)
    states = [(start - first, end - first, image, y) for start, end, image, y in caption_states(episode['captions'], episode['speakers'])]
    tags = [{**tag, 'image': tag_image(tag['text'], tag['colour'], tag.get('size', 66)), 'start': tag['start'] - first, 'end': tag['end'] - first} for tag in episode.get('tags') or []]
    ask = question_image(episode['question']) if episode.get('question') else None
    ask_from = body - float(episode.get('question_seconds', 2.6))
    reader = subprocess.Popen(['ffmpeg', '-v', 'fatal', '-ss', f'{first:.3f}', '-t', f'{body:.3f}', '-i', str(scene), '-vf',
                               f'scale={W}:{H}:force_original_aspect_ratio=increase:flags=lanczos,crop={W}:{H},fps={FPS}',
                               '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'], stdout=subprocess.PIPE)
    silent = Path(out).with_suffix('.silent.mp4')
    writer = subprocess.Popen(['ffmpeg', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{W}x{H}', '-r', str(FPS), '-i', '-',
                               '-an', '-c:v', 'libx264', '-preset', 'medium', '-crf', '17', '-pix_fmt', 'yuv420p', '-profile:v', 'high',
                               '-movflags', '+faststart', str(silent)], stdin=subprocess.PIPE)
    size, picture = W * H * 3, None
    for number in range(frames):
        at = (number + 0.5) / FPS - COVER_HOLD
        if at < 0:
            writer.stdin.write(cover.tobytes())
            continue
        data = reader.stdout.read(size)
        if len(data) == size:
            picture = Image.frombytes('RGB', (W, H), data)
        image = picture.convert('RGBA')
        inked(image, at + first, episode.get('inks') or [])
        image = zoomed(image, at + first, episode.get('zooms') or [])
        for start, end, layer, y in states:
            if start <= at < end:
                image.alpha_composite(layer, ((W - layer.width) // 2, y - layer.height // 2))
                break
        for tag in tags:
            if tag['start'] <= at < tag['end']:
                layer = pop(tag['image'], at - tag['start'])
                image.alpha_composite(layer, (max(0, min(W - layer.width, int(tag['x'] - layer.width / 2))), max(0, int(tag['y'] - layer.height / 2))))
        if ask is not None and at >= ask_from:
            image.alpha_composite(with_alpha(ask, min(1.0, (at - ask_from) / QUESTION_FADE)), ((W - ask.width) // 2, int(episode.get('question_y', 300))))
        image.alpha_composite(badge, BADGE_XY)
        writer.stdin.write(image.convert('RGB').tobytes())
    writer.stdin.close()
    reader.terminate()
    reader.stdout.close()
    reader.wait()
    if writer.wait() != 0:
        raise RuntimeError('video encode failed')
    # Sound: the scene's own noises (its voices muted where ours speak), our voices, the hits, and the music that
    # makes room for the voices by itself.
    given, filters, names = [], [], []
    delay, layout = int(COVER_HOLD * 1000), 'aresample=48000,aformat=channel_layouts=stereo'
    if sound and not episode.get('mute_scene'):
        # A soft gate, 60 ms on each side: 1 outside every muted stretch, 0 inside.
        gates = [f'clip((max({start - first:.3f}-t,t-{end - first:.3f}))/0.06,0,1)' for start, end in episode.get('scene_mute') or []]
        quiet = f",volume='{'*'.join(gates)}':eval=frame" if gates else ''
        given += ['-ss', f'{first:.3f}', '-t', f'{body:.3f}', '-i', str(scene)]
        filters.append(f"[{len(names)}:a]{layout},volume={episode.get('scene_db', 0)}dB{quiet},adelay={delay}:all=1[a{len(names)}]")
        names.append(f'[a{len(names)}]')
    for extra in episode.get('sounds') or []:
        index = len(names)
        given += ['-i', str(folder / extra['file'])]
        filters.append(f"[{index}:a]{layout},volume={extra.get('db', 0)}dB,adelay={delay + int(max(0, extra['at'] - first) * 1000)}:all=1[a{index}]")
        names.append(f'[a{index}]')
    if voices:
        index = len(names)
        given += ['-ss', f'{first:.3f}', '-i', str(voices)]
        filters.append(f"[{index}:a]{layout},apad,atrim=0:{body:.3f},adelay={delay}:all=1,asplit=2[a{index}][key]")
        names.append(f'[a{index}]')
    beds = episode.get('music') or []
    beds = beds if isinstance(beds, list) else [beds]
    if beds:
        # One piece or several: each starts at its scene second ("at") from its own second ("from") and ends where the next begins
        # (or at "until", for a silence).
        parts = []
        for number, bed in enumerate(beds):
            begin = COVER_HOLD + bed['at'] - first if 'at' in bed else 0.0
            end = COVER_HOLD + (bed.get('until') or beds[number + 1]['at']) - first if bed.get('until') or number + 1 < len(beds) else total
            fade = 0.8 if number + 1 == len(beds) else 0.12
            index = len(names) + number
            given += ['-ss', f"{bed.get('from', 0):.3f}", '-i', str(folder / bed['file'])]
            filters.append(f"[{index}:a]{layout},atrim=0:{end - begin:.3f},volume={bed.get('db', -14)}dB,afade=t=in:d=0.04,"
                           f"afade=t=out:st={end - begin - fade:.3f}:d={fade},adelay={int(begin * 1000)}:all=1[m{number}]")
            parts.append(f'[m{number}]')
        filters.append(f"{''.join(parts)}amix=inputs={len(parts)}:duration=longest:normalize=0[bed]")
        filters.append('[bed][key]sidechaincompress=threshold=0.03:ratio=6:attack=30:release=350[music]' if voices else '[bed]anull[music]')
        names.append('[music]')
    elif voices:
        filters.append('[key]anullsink')
    mix = Path(out).with_suffix('.wav')
    subprocess.run(['ffmpeg', '-v', 'error', '-y', *given, '-filter_complex', ';'.join(filters) + ';' + ''.join(names) +
                    f'amix=inputs={len(names)}:duration=longest:normalize=0,apad,atrim=0:{total:.3f}[a]', '-map', '[a]', '-c:a', 'pcm_s16le', str(mix)], check=True)
    text = subprocess.run(['ffmpeg', '-hide_banner', '-i', str(mix), '-af', 'loudnorm=I=-14:TP=-1.5:LRA=11:print_format=json', '-f', 'null', '-'],
                          capture_output=True, text=True).stderr
    level = json.loads(text[text.rindex('{'):text.rindex('}') + 1])
    tune = (f"loudnorm=I=-14:TP=-1.5:LRA=11:measured_I={level['input_i']}:measured_TP={level['input_tp']}:measured_LRA={level['input_lra']}:"
            f"measured_thresh={level['input_thresh']}:offset={level['target_offset']}:linear=true")
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', str(silent), '-i', str(mix), '-map', '0:v', '-map', '1:a', '-af', tune + ',aresample=48000',
                    '-c:v', 'copy', '-c:a', 'aac', '-b:a', '192k', '-ar', '48000', '-movflags', '+faststart', '-shortest', str(out)], check=True)
    silent.unlink()
    mix.unlink()
    if voices:
        voices.unlink()
    return {'final': str(out), 'cover': str(cover_path), 'seconds': round(total, 2)}


if __name__ == '__main__':
    print(json.dumps(finish(json.loads(Path(sys.argv[1]).read_text()), Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4] if len(sys.argv) > 4 else None)))
