"""Finishes a story Short: the scene, its captions, the cover, the badge and the closing question, as one 9:16 file.

    python -m tools.story_short.cut episode.json scene.mp4 out.mp4

episode.json: {"cover": {"image", "lines": [...]}, "speakers": {"bhai": {"colour": "#..."}}, "question": "...",
"captions": [{"who", "text", "start", "end"}], "music": {"file", "db"}, "trim": [start, end], "sounds": [{"file", "at", "db"}]}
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
                states.append([word['start'], end, words_image(texts, index, tint)])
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


def finish(episode, scene, out, folder=None):
    folder = Path(folder or Path(scene).parent)
    length, sound = probe(scene)
    first, last = (episode.get('trim') or [0, length])
    last = min(last, length)
    body = last - first
    total = COVER_HOLD + body
    frames = round(total * FPS)
    badge = badge_image()
    cover = cover_image(Image.open(folder / episode['cover']['image']), episode['cover']['lines'], badge)
    cover_path = Path(out).with_name(Path(out).stem + '-cover.png')
    cover.save(cover_path)
    states = [(start - first, end - first, image) for start, end, image in caption_states(episode['captions'], episode['speakers'])]
    ask = question_image(episode['question']) if episode.get('question') else None
    ask_from = body - float(episode.get('question_seconds', 2.6))
    reader = subprocess.Popen(['ffmpeg', '-v', 'error', '-ss', f'{first:.3f}', '-t', f'{body:.3f}', '-i', str(scene), '-vf',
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
        for start, end, layer in states:
            if start <= at < end:
                image.alpha_composite(layer, ((W - layer.width) // 2, CAPTION_Y - layer.height // 2))
                break
        if ask is not None and at >= ask_from:
            image.alpha_composite(with_alpha(ask, min(1.0, (at - ask_from) / QUESTION_FADE)), ((W - ask.width) // 2, 300))
        image.alpha_composite(badge, BADGE_XY)
        writer.stdin.write(image.convert('RGB').tobytes())
    writer.stdin.close()
    reader.stdout.close()
    reader.terminate()
    if writer.wait() != 0:
        raise RuntimeError('video encode failed')
    given, filters, names = [], [], []
    delay = int(COVER_HOLD * 1000)
    if sound and not episode.get('mute_scene'):
        given += ['-ss', f'{first:.3f}', '-t', f'{body:.3f}', '-i', str(scene)]
        filters.append(f"[{len(names)}:a]aresample=48000,aformat=channel_layouts=stereo,volume={episode.get('scene_db', 0)}dB,adelay={delay}:all=1[a0]")
        names.append('[a0]')
    for extra in [*(episode.get('sounds') or []), *([dict(episode['music'], at=0, music=True)] if episode.get('music') else [])]:
        index = len(names)
        given += ['-i', str(folder / extra['file'])]
        tail = f",atrim=0:{body:.3f},afade=t=out:st={max(0, body - 1.2):.3f}:d=1.2" if extra.get('music') else ''
        filters.append(f"[{index}:a]aresample=48000,aformat=channel_layouts=stereo,volume={extra.get('db', 0)}dB{tail},"
                       f"adelay={delay + int(max(0, extra['at'] - first) * 1000)}:all=1[a{index}]")
        names.append(f'[a{index}]')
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
    return {'final': str(out), 'cover': str(cover_path), 'seconds': round(total, 2)}


if __name__ == '__main__':
    print(json.dumps(finish(json.loads(Path(sys.argv[1]).read_text()), Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4] if len(sys.argv) > 4 else None)))
