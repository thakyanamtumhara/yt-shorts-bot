"""Makes the pieces of a story Short in the cloud, where the keys are: pictures, clips, voices, sounds, music.

    STORY_JOBS='[{"id": "...", "kind": "..."}]' python -m tools.story_short.gen

Each job writes story_out/<id>.<ext>; story_out/report.json says what came back and what it cost. Jobs of one run go in
parallel, a few per service. A job that fails is reported and never stops the others. No key is ever printed.

kinds
  probe      which video models Replicate and fal offer this account, and how much ElevenLabs credit is left
  voices     shared ElevenLabs voices: {"search": "...", "language": "hi", "gender": "...", "page_size": 30}
  image      {"prompt", "refs": ["file", ...], "model", "aspect_ratio", "size"}
  clip       {"prompt", "first": "file", "last": "file", "refs": [...], "seconds": 3..15, "resolution", "model"}
  replicate  {"model": "owner/name", "input": {...}, "files": {"image": "file"}}
  dialogue   {"turns": [{"voice_id", "text"}], "stability", "seed", "model"}  → mp3 + timings
  judge      {"prompt", "files": ["clip.mp4", "voice.mp3"], "model"}  → what a watching and listening model says
  add_voice  {"voice_id", "public_owner_id", "name"}: a shared voice into our own list (needed before it can speak)
  transcribe {"file"}: every word with its time (Hindi), for the captions and to prove what was really said
  revoice    {"file", "voice_id", "model"}: the same performance in another voice, timing kept, so lips stay in sync
  isolate    {"file"}: only the voices of a clip
  sfx        {"prompt", "seconds", "influence"}
  music      {"prompt"}
Files are looked for in story_in/ (an earlier run's artifact) and in assets/story/; a finished file may also be a link on our
own website (/p/...).
"""

import base64
from concurrent.futures import ThreadPoolExecutor
import json
import mimetypes
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time

import requests

ROOT = Path(__file__).resolve().parents[2]
HOME = 'https://www.bulkplaintshirt.com/p/'
OUT, IN, ASSETS = ROOT / 'story_out', ROOT / 'story_in', ROOT / 'assets' / 'story'
GOOGLE = 'https://generativelanguage.googleapis.com/v1beta'
ELEVEN = 'https://api.elevenlabs.io/v1'
REPLICATE = 'https://api.replicate.com/v1'
IMAGE_MODEL = 'gemini-nano-banana-3'
CLIP_MODEL = 'gemini-omni-1.2-flash'
JUDGE_MODEL = 'gemini-3.8-flash'
CLIP_PRICE = {'360p': 0.023, '720p': 0.07, '1080p': 0.104, '4k': 0.209}
# ElevenLabs credit is shared with the live phone line: a run stops asking for voice when less than this is left.
CREDIT_FLOOR = 60_000
LIMITS = {'google': 4, 'eleven': 2, 'replicate': 3}
GATES = {name: threading.Semaphore(count) for name, count in LIMITS.items()}


class JobError(RuntimeError):
    pass


def secret(*names):
    for name in names:
        value = os.environ.get(name, '').strip()
        if value:
            return value
    raise JobError(f'{names[0]} is not set')


def clean(text):
    """An error text without anything that could be a key."""
    return re.sub(r'[A-Za-z0-9_\-]{28,}', '…', str(text))[:500]


def find(name):
    if str(name).startswith(HOME):
        path = IN / str(name).rsplit('/', 1)[-1]
        if not path.exists():
            IN.mkdir(exist_ok=True)
            whole = path.with_name(f'{threading.get_ident()}-{path.name}')
            whole.write_bytes(requests.get(name, timeout=300).content)
            whole.replace(path)
        return path
    for folder in (IN, OUT, ASSETS):
        for path in [folder / name, *sorted(folder.rglob(Path(name).name))]:
            if path.is_file():
                return path
    raise JobError(f'file {name} not found')


def inline(name):
    path = find(name)
    return base64.b64encode(path.read_bytes()).decode(), mimetypes.guess_type(path.name)[0] or 'image/png'


def post(url, gate, tries=3, **kwargs):
    for attempt in range(1, tries + 1):
        with GATES[gate]:
            reply = requests.post(url, timeout=900, **kwargs)
        if reply.ok:
            return reply
        if reply.status_code in (429, 500, 502, 503, 504) and attempt < tries:
            time.sleep(20 * attempt)
            continue
        raise JobError(f'HTTP {reply.status_code}: {clean(reply.text)}')


def walk(node, want):
    """Every dict inside an answer for which want(dict) is true."""
    if isinstance(node, dict):
        if want(node):
            yield node
        for value in node.values():
            yield from walk(value, want)
    elif isinstance(node, list):
        for value in node:
            yield from walk(value, want)


def job_probe(job):
    out = {}
    try:
        head = {'Authorization': 'Bearer ' + secret('REPLICATE_API_TOKEN')}
        out['replicate_account'] = requests.get(REPLICATE + '/account', headers=head, timeout=30).status_code
        names = {}
        for collection in ('image-to-video', 'text-to-video', 'lipsync'):
            reply = requests.get(f'{REPLICATE}/collections/{collection}', headers=head, timeout=60)
            if reply.ok:
                names[collection] = [f"{m['owner']}/{m['name']}" for m in reply.json().get('models', [])]
            else:
                names[collection] = f'HTTP {reply.status_code}'
        out['replicate_models'] = names
    except Exception as error:
        out['replicate'] = clean(error)
    try:
        reply = requests.get('https://rest.alpha.fal.ai/billing/user_balance',
                             headers={'Authorization': 'Key ' + secret('FAL_KEY')}, timeout=30)
        out['fal'] = f'HTTP {reply.status_code}: {clean(reply.text)[:120]}'
    except Exception as error:
        out['fal'] = clean(error)
    out['eleven'] = credit()
    reply = requests.get(GOOGLE + '/models', params={'key': secret('GEMINI_PREPAY_KEY', 'GOOGLE_API_KEY'), 'pageSize': 200}, timeout=60)
    out['google_models'] = [m['name'].split('/')[-1] for m in reply.json().get('models', [])
                            if re.search('image|banana|omni|veo|lyria', m['name'])] if reply.ok else f'HTTP {reply.status_code}'
    (OUT / f"{job['id']}.json").write_text(json.dumps(out, indent=1))
    return {'files': [f"{job['id']}.json"], **out}


def credit():
    reply = requests.get(ELEVEN + '/user/subscription', headers={'xi-api-key': secret('ELEVENLABS_API_KEY')}, timeout=30)
    if not reply.ok:
        return {'error': reply.status_code}
    data = reply.json()
    return {'tier': data.get('tier'), 'used': data.get('character_count'), 'limit': data.get('character_limit'),
            'left': (data.get('character_limit') or 0) - (data.get('character_count') or 0),
            'resets': data.get('next_character_count_reset_unix')}


def need_credit():
    left = credit().get('left')
    if left is None or left < CREDIT_FLOOR:
        raise JobError(f'ElevenLabs credit {left} is under the floor {CREDIT_FLOOR}: the live phone line needs it')


def job_voices(job):
    head = {'xi-api-key': secret('ELEVENLABS_API_KEY')}
    params = {key: job[key] for key in ('search', 'language', 'gender', 'age', 'accent', 'use_cases', 'page_size', 'sort', 'category') if job.get(key)}
    reply = requests.get(ELEVEN + '/shared-voices', headers=head, params=params, timeout=60)
    if not reply.ok:
        raise JobError(f'HTTP {reply.status_code}: {clean(reply.text)}')
    keep = ('voice_id', 'public_owner_id', 'name', 'gender', 'age', 'accent', 'descriptive', 'use_case', 'category', 'description',
            'preview_url', 'cloned_by_count', 'usage_character_count_1y', 'language', 'rate')
    found = [{key: voice.get(key) for key in keep} for voice in reply.json().get('voices', [])]
    (OUT / f"{job['id']}.json").write_text(json.dumps(found, ensure_ascii=False, indent=1))
    return {'files': [f"{job['id']}.json"], 'count': len(found)}


def job_image(job):
    content = []
    for name in job.get('refs') or []:
        data, mime = inline(name)
        content.append({'type': 'image', 'data': data, 'mime_type': mime})
    content.append({'type': 'text', 'text': job['prompt']})
    model = job.get('model', IMAGE_MODEL)
    reply = post(GOOGLE + '/interactions', 'google', headers={'x-goog-api-key': secret('GEMINI_PREPAY_KEY', 'GOOGLE_API_KEY'), 'Api-Revision': '2026-05-20'},
                 json={'model': model, 'input': content, 'store': False, 'response_format': {
                     'type': 'image', 'mime_type': 'image/jpeg', 'aspect_ratio': job.get('aspect_ratio', '9:16'), 'image_size': job.get('size', '2K')}}).json()
    images = [node for node in walk(reply, lambda node: node.get('type') == 'image' and node.get('data'))]
    if not images:
        raise JobError('no picture came back: ' + clean(json.dumps(reply)[:500]))
    name = job['id'] + ('.png' if 'png' in str(images[-1].get('mime_type')) else '.jpg')
    (OUT / name).write_bytes(base64.b64decode(images[-1]['data']))
    return {'files': [name], 'model': model, 'usd': {'1K': 0.034, '2K': 0.05, '4K': 0.113}.get(job.get('size', '2K'), 0.05)}


def job_clip(job):
    seconds = min(15, max(3, round(float(job.get('seconds', 5)))))
    resolution = job.get('resolution', '720p')
    model = job.get('model', CLIP_MODEL)
    content = []
    for name in [job.get('first'), job.get('last'), *(job.get('refs') or [])]:
        if name:
            data, mime = inline(name)
            content.append({'type': 'image', 'data': data, 'mime_type': mime})
    content.append({'type': 'text', 'text': job['prompt']})
    form = {'type': 'video', 'resolution': resolution, 'duration': f'{seconds}s'}
    if not (job.get('first') and not job.get('refs')) or job.get('aspect_ratio'):
        form['aspect_ratio'] = job.get('aspect_ratio', '9:16')
    body = {'model': model, 'input': content if len(content) > 1 else job['prompt'], 'store': False, 'response_format': form}
    if job.get('task'):
        body['generation_config'] = {'video_config': {'task': job['task']}}
    key = secret('GEMINI_PREPAY_KEY', 'GOOGLE_API_KEY')
    reply = post(GOOGLE + '/interactions', 'google', params={'key': key}, json=body).json()
    from tools.omni_video import _find_video
    found = _find_video(reply)
    if not found:
        raise JobError('no clip came back: ' + clean(json.dumps(reply)[:500]))
    name = job['id'] + '.mp4'
    if found.get('data'):
        (OUT / name).write_bytes(base64.b64decode(found['data']))
    else:
        from tools.omni_video import _download
        _download(found['uri'], key, str(OUT / name), time.time() + 600)
    return {'files': [name], 'model': model, 'usd': round(seconds * CLIP_PRICE.get(resolution, 0.07), 3)}


def job_replicate(job):
    head = {'Authorization': 'Bearer ' + secret('REPLICATE_API_TOKEN')}
    given = dict(job.get('input') or {})
    for field, names in (job.get('files') or {}).items():
        urls = []
        for name in names if isinstance(names, list) else [names]:
            data, mime = inline(name)
            urls.append(f'data:{mime};base64,{data}')
        given[field] = urls if isinstance(names, list) else urls[0]
    run = post(f"{REPLICATE}/models/{job['model']}/predictions", 'replicate', headers=head, json={'input': given}).json()
    deadline = time.time() + 1500
    while run.get('status') not in ('succeeded', 'failed', 'canceled') and time.time() < deadline:
        time.sleep(8)
        run = requests.get(run['urls']['get'], headers=head, timeout=60).json()
    if run.get('status') != 'succeeded':
        raise JobError(f"{run.get('status')}: {clean(run.get('error'))}")
    output = run['output'][0] if isinstance(run['output'], list) else run['output']
    name = job['id'] + (Path(str(output).split('?')[0]).suffix or '.mp4')
    (OUT / name).write_bytes(requests.get(output, timeout=300).content)
    return {'files': [name], 'model': job['model'], 'metrics': run.get('metrics')}


def job_dialogue(job):
    need_credit()
    body = {'inputs': [{'text': turn['text'], 'voice_id': turn['voice_id']} for turn in job['turns']],
            'model_id': job.get('model', 'eleven_v4'), 'settings': {'stability': job.get('stability', 0.5)}}
    if job.get('language'):
        body['language_code'] = job['language']
    if job.get('seed') is not None:
        body['seed'] = job['seed']
    reply = post(ELEVEN + '/text-to-dialogue/with-timestamps', 'eleven', params={'output_format': 'mp3_44100_192'},
                 headers={'xi-api-key': secret('ELEVENLABS_API_KEY')}, json=body).json()
    (OUT / f"{job['id']}.mp3").write_bytes(base64.b64decode(reply['audio_base64']))
    (OUT / f"{job['id']}.json").write_text(json.dumps({'turns': job['turns'], 'alignment': reply.get('alignment'),
                                                       'segments': reply.get('voice_segments')}, ensure_ascii=False))
    return {'files': [f"{job['id']}.mp3", f"{job['id']}.json"], 'characters': sum(len(turn['text']) for turn in job['turns'])}


def job_add_voice(job):
    reply = post(f"{ELEVEN}/voices/add/{job['public_owner_id']}/{job['voice_id']}", 'eleven',
                 headers={'xi-api-key': secret('ELEVENLABS_API_KEY')}, json={'new_name': job['name']}).json()
    return {'files': [], 'voice_id': reply.get('voice_id')}


def job_judge(job):
    content = []
    for name in job['files']:
        data, mime = inline(name)
        content.append({'type': mime.split('/')[0], 'data': data, 'mime_type': 'audio/mp3' if mime == 'audio/mpeg' else mime})
    content.append({'type': 'text', 'text': job['prompt']})
    model = job.get('model', JUDGE_MODEL)
    reply = post(GOOGLE + '/interactions', 'google', headers={'x-goog-api-key': secret('GEMINI_PREPAY_KEY', 'GOOGLE_API_KEY'), 'Api-Revision': '2026-05-20'},
                 json={'model': model, 'input': content, 'store': False}).json()
    text = '\n'.join(node['text'] for node in walk(reply, lambda node: node.get('type') == 'text' and isinstance(node.get('text'), str)))
    if not text.strip():
        raise JobError('no answer: ' + clean(json.dumps(reply)[:500]))
    (OUT / f"{job['id']}.txt").write_text(text)
    return {'files': [f"{job['id']}.txt"], 'model': model, 'says': text[:1500]}


def sound_of(name):
    """The file itself, or the sound track of a clip as mp3."""
    path = find(name)
    if path.suffix != '.mp4':
        return path
    out = OUT / (path.stem + '-sound.mp3')
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', str(path), '-vn', '-b:a', '192k', str(out)], check=True)
    return out


def job_transcribe(job):
    path = sound_of(job['file'])
    with GATES['eleven']:
        reply = requests.post(ELEVEN + '/speech-to-text', headers={'xi-api-key': secret('ELEVENLABS_API_KEY')}, timeout=600,
                              data={'model_id': job.get('model', 'scribe_v2'), 'language_code': job.get('language', 'hi'), 'diarize': 'true',
                                    'tag_audio_events': 'true', 'timestamps_granularity': 'word'},
                              files={'file': (path.name, path.read_bytes(), 'audio/mpeg')})
    if not reply.ok:
        raise JobError(f'HTTP {reply.status_code}: {clean(reply.text)}')
    data = reply.json()
    (OUT / f"{job['id']}.json").write_text(json.dumps(data, ensure_ascii=False))
    return {'files': [f"{job['id']}.json"], 'text': data.get('text')}


def job_revoice(job):
    need_credit()
    path = sound_of(job['file'])
    with GATES['eleven']:
        reply = requests.post(f"{ELEVEN}/speech-to-speech/{job['voice_id']}", params={'output_format': 'mp3_44100_192'}, timeout=600,
                              headers={'xi-api-key': secret('ELEVENLABS_API_KEY')},
                              data={'model_id': job.get('model', 'eleven_multilingual_sts_v2'),
                                    'remove_background_noise': 'true' if job.get('clean') else 'false',
                                    'voice_settings': json.dumps(job.get('settings') or {'stability': 0.4, 'similarity_boost': 0.8, 'style': 0.3})},
                              files={'audio': (path.name, path.read_bytes(), 'audio/mpeg')})
    if not reply.ok:
        raise JobError(f'HTTP {reply.status_code}: {clean(reply.text)}')
    (OUT / f"{job['id']}.mp3").write_bytes(reply.content)
    return {'files': [f"{job['id']}.mp3"]}


def job_isolate(job):
    need_credit()
    path = sound_of(job['file'])
    with GATES['eleven']:
        reply = requests.post(ELEVEN + '/audio-isolation', headers={'xi-api-key': secret('ELEVENLABS_API_KEY')}, timeout=600,
                              files={'audio': (path.name, path.read_bytes(), 'audio/mpeg')})
    if not reply.ok:
        raise JobError(f'HTTP {reply.status_code}: {clean(reply.text)}')
    (OUT / f"{job['id']}.mp3").write_bytes(reply.content)
    return {'files': [f"{job['id']}.mp3"]}


def job_sfx(job):
    need_credit()
    body = {'text': job['prompt'], 'model_id': job.get('model', 'eleven_text_to_sound_v3'), 'prompt_influence': job.get('influence', 0.5)}
    if job.get('seconds'):
        body['duration_seconds'] = float(job['seconds'])
    reply = post(ELEVEN + '/sound-generation', 'eleven', headers={'xi-api-key': secret('ELEVENLABS_API_KEY')}, json=body)
    (OUT / f"{job['id']}.mp3").write_bytes(reply.content)
    return {'files': [f"{job['id']}.mp3"]}


def job_music(job):
    """Lyria 4: one request makes 45 s or more of 48 kHz stereo; the cutter trims it."""
    model = job.get('model', 'lyria-4')
    reply = post(GOOGLE + '/interactions', 'google', headers={'x-goog-api-key': secret('GEMINI_PREPAY_KEY', 'GOOGLE_API_KEY'), 'Api-Revision': '2026-05-20'},
                 json={'model': model, 'input': job['prompt'], 'store': False}).json()
    sounds = [node for node in walk(reply, lambda node: node.get('type') == 'audio' and node.get('data'))]
    if not sounds:
        raise JobError('no music came back: ' + clean(json.dumps(reply)[:500]))
    name = job['id'] + ('.wav' if 'wav' in str(sounds[-1].get('mime_type')) else '.mp3')
    (OUT / name).write_bytes(base64.b64decode(sounds[-1]['data']))
    return {'files': [name], 'model': model, 'usd': 0.10}


KINDS = {name[4:]: function for name, function in list(globals().items()) if name.startswith('job_')}


def one(job):
    began = time.time()
    try:
        done = {'ok': True, **KINDS[job['kind']](job)}
    except Exception as error:
        done = {'ok': False, 'error': f'{type(error).__name__}: {clean(error)}'}
    done = {'id': job.get('id'), 'kind': job.get('kind'), 'took': round(time.time() - began, 1), **done}
    print(('✅' if done['ok'] else '❌'), json.dumps(done, ensure_ascii=False)[:2500], flush=True)
    return done


def main():
    jobs = json.loads(os.environ.get('STORY_JOBS') or '[]')
    if not jobs or len({job['id'] for job in jobs}) != len(jobs) or any(not re.fullmatch(r'[A-Za-z0-9_\-]{1,60}', job['id']) or job['kind'] not in KINDS for job in jobs):
        raise SystemExit('STORY_JOBS needs jobs with their own id and a known kind')
    OUT.mkdir(exist_ok=True)
    with ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(one, jobs))
    (OUT / 'report.json').write_text(json.dumps(results, ensure_ascii=False, indent=1))
    print(f"{sum(item['ok'] for item in results)} of {len(results)} made, about ${sum(item.get('usd') or 0 for item in results):.2f} on Google")
    return 0 if any(item['ok'] for item in results) else 1


if __name__ == '__main__':
    sys.exit(main())
