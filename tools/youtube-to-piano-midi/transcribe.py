"""Create piano stems, editable performance data and two verified MIDI files."""
import argparse
import json
import os
import random
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import numpy as np
import soundfile as sf
import torch

from export_midi import export, save_tables
from performance import checkpoint, combine, kong_events, transkun_events

RATE = 44100


def video_url(link):
    url = urlparse(link)
    parts = url.path.strip('/').split('/')
    if url.hostname in ('youtu.be', 'www.youtu.be'):
        key = parts[0]
    elif url.hostname in ('youtube.com', 'www.youtube.com', 'music.youtube.com', 'm.youtube.com'):
        if parts[0] in ('live', 'embed', 'shorts') and len(parts) > 1:
            key = parts[1]
        else:
            key = parse_qs(url.query).get('v', [''])[0]
    else:
        raise ValueError('Supply an existing local audio file or a YouTube video URL.')
    if not re.fullmatch(r'[A-Za-z0-9_-]{11}', key):
        raise ValueError('Expected one YouTube video, including its video ID.')
    return 'https://www.youtube.com/watch?v=' + key


def _find_js_runtime():
    """Locate a JS runtime (prefer deno in the active venv) so yt-dlp can solve YouTube's n-challenge."""
    import sys
    venv_bin = Path(sys.executable).resolve().parent
    candidates = [
        ('deno', venv_bin / 'deno'),
        ('deno', Path.home() / '.deno' / 'bin' / 'deno'),
    ]
    for name, p in candidates:
        if p.is_file():
            return f'{name}:{p}'
    for name in ('deno', 'node', 'bun'):
        found = shutil.which(name)
        if found:
            return f'{name}:{found}'
    return ''


def _yt_dlp_cmd():
    """Always prefer the yt-dlp inside the active Python environment so stale Homebrew yt-dlp binaries never hijack PATH."""
    import sys
    venv_yt = Path(sys.executable).resolve().parent / 'yt-dlp'
    if venv_yt.is_file():
        return [str(venv_yt)]
    try:
        import yt_dlp  # noqa: F401
        return [sys.executable, '-m', 'yt_dlp']
    except ImportError:
        return ['yt-dlp']


def obtain(src, ref):
    path = Path(src).expanduser()
    if path.is_file():
        target = ref / ('Original' + path.suffix.lower())
        shutil.copyfile(path, target)
        return target, path.name
    link = video_url(src)
    print('Downloading audio from YouTube', flush=True)
    js_rt = _find_js_runtime()
    base = _yt_dlp_cmd() + [
        '--ignore-config', '--no-playlist', '--no-progress',
        '--no-simulate', '--print', 'after_move:filepath',
        '--retries', '3', '--fragment-retries', '3', '--retry-sleep', '1',
    ]
    if js_rt:
        base += ['--js-runtimes', js_rt, '--remote-components', 'ejs:github']

    strategies = [
        ['-f', 'bestaudio[ext=m4a]/bestaudio/best'],
        ['--extractor-args', 'youtube:player_client=tv,web_safari,ios', '-f', 'bestaudio[ext=m4a]/bestaudio/best'],
        ['--extractor-args', 'youtube:player_client=android_vr,mweb', '-f', 'bestaudio/best'],
    ]

    last_err = ''
    for idx, extra in enumerate(strategies):
        # Clean any partial file from a prior failed strategy
        for leftover in ref.glob('Original.*'):
            try:
                leftover.unlink()
            except OSError:
                pass
        if idx > 0:
            print(f'Retrying YouTube download with fallback client ({idx + 1}/{len(strategies)})...', flush=True)
        cmd = base + extra + ['-o', str(ref / 'Original.%(ext)s'), link]
        result = subprocess.run(cmd, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if result.stderr:
            for line in result.stderr.strip().splitlines():
                print(line, flush=True)
        if result.returncode == 0 and result.stdout.strip():
            cand = Path(result.stdout.strip().splitlines()[-1]).resolve()
            if cand.parent == ref.resolve() and cand.is_file() and cand.stat().st_size > 1024:
                return cand, link
        err_lines = [ln.strip() for ln in (result.stderr or '').splitlines() if 'ERROR:' in ln]
        last_err = err_lines[-1] if err_lines else (result.stderr.strip().splitlines()[-1] if result.stderr.strip() else f'yt-dlp exit {result.returncode}')

    raise RuntimeError(f'YouTube download failed: {last_err}')


def decode(path):
    print('Decoding stereo audio', flush=True)
    with tempfile.TemporaryDirectory() as tmp:
        wav = Path(tmp)/'decoded.wav'
        result = subprocess.run(
            ['ffmpeg', '-v', 'error', '-xerror', '-nostdin', '-protocol_whitelist', 'file',
             '-i', str(path), '-map', '0:a:0', '-vn', '-ac', '2', '-ar', str(RATE),
             '-c:a', 'pcm_f32le', str(wav)],
            capture_output=True, text=True,
        )
        if result.returncode:
            if 'matches no streams' in result.stderr:
                raise ValueError('This file has no audio track.')
            raise ValueError('Could not decode the audio track. Check that the file opens in a media player.')
        x, sr = sf.read(wav, dtype='float32')
    if sr != RATE or len(x) < RATE or not np.isfinite(x).all() or np.max(np.abs(x)) < 1e-7:
        raise ValueError('Missing, silent, or invalid source audio.')
    return x


def aligned(path, x):
    other = decode(path)
    if other.shape != x.shape:
        raise ValueError(f'{path} must be sample aligned with the source, got {len(other)} vs {len(x)}')
    return other


def split(x, dest, args):
    if args.solo:
        parts = {'01 Piano': x}
    else:
        from demucs.api import Separator
        print('Separating piano and backing parts', flush=True)
        separator = Separator(model='htdemucs_6s', device=args.device, overlap=.4, shifts=1)
        _, split = separator.separate_tensor(torch.from_numpy(x.T.copy()), sr=RATE)
        waves = {k: v.detach().cpu().numpy().T for k, v in split.items()}
        if 'piano' not in waves:
            raise ValueError('The selected model has no dedicated piano stem.')
        parts = {'01 Piano': aligned(args.piano,x) if args.piano else waves['piano']}
        vocals = waves['vocals']
        if args.lead:
            lead = aligned(args.lead,x)
            parts.update({'02 Lead vocal': lead, '03 Vocal remainder': vocals-lead})
        else:
            parts['02 Vocals'] = vocals
        parts.update({'04 Bass': waves['bass'], '05 Drums': waves['drums'],
                      '06 Guitar estimate': waves['guitar']})
        residual = x.copy()
        for y in parts.values():
            residual -= y
        parts['07 Other and residual'] = residual
    summed = np.zeros_like(x, dtype=np.float64)
    for name, y in parts.items():
        if y.shape != x.shape or not np.isfinite(y).all():
            raise ValueError(f'Bad stem {name}')
        # Retain peaks above full scale instead of clipping or rescaling individual parts.
        subtype = 'FLOAT' if abs(y).max() >= .999999 else 'PCM_24'
        file = dest / (name + '.wav')
        sf.write(file, y, RATE, subtype=subtype)
        z, sr = sf.read(file)
        if z.shape != x.shape or sr != RATE:
            raise ValueError(f'Stem duration mismatch in {name}')
        summed += z
    error = float(abs(summed-x).max())
    if error > 5e-6:
        raise ValueError(f'Recombined stems differ by {error} peak')
    return parts['01 Piano'], error


def run(args):
    out = args.output.expanduser().resolve()
    out.mkdir(parents=True, exist_ok=True)
    if any(out.iterdir()):
        raise FileExistsError('Use an empty output directory. Earlier work is preserved.')
    ref, stems = out/'Reference', out/'Stems'
    ref.mkdir()
    stems.mkdir()
    random.seed(0)
    torch.manual_seed(0)
    torch.set_num_threads(min(5, os.cpu_count() or 1))
    source, identity = obtain(args.source, ref)
    x = decode(source)
    seconds = len(x)/RATE
    piano, difference = split(x, stems, args)
    data = dict(source=identity, frames=len(x), sample_rate=RATE, seconds=seconds,
                stem_sum_peak_error=difference, solo_source=args.solo,
                piano_override=bool(args.piano), lead_override=bool(args.lead))
    (ref/'Source.json').write_text(json.dumps(data, indent=2)+'\n')
    mono = piano.mean(axis=1)
    if abs(mono).max() < 1e-6:
        raise ValueError('Silent mono piano. Check separation and phase cancellation.')
    print('Transcribing with Transkun', flush=True)
    tk = transkun_events(mono)
    (ref/'Transkun.json').write_text(json.dumps(tk))
    high = []
    if not args.single_model:
        print('Cross-checking attacks and pedal changes with the Kong model', flush=True)
        high = kong_events(mono, checkpoint(args.kong.expanduser()))
        (ref/'Kong.json').write_text(json.dumps(high))
    print('Combining model outputs and exporting MIDI', flush=True)
    notes, pedals = combine(tk, high, seconds)
    save_tables(ref, notes, pedals)
    export(out, seconds)
    print(f'{len(notes)} notes, {sum(r[-1]=="both models" for r in notes)} supported by both models.')
    print(f'{seconds:.6f} seconds. Stem recombination peak error {difference:.3g}.')
    print('Review the single-model events, pedal changes and rapid repeats before delivery.')


def parse():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('source', help='One YouTube URL or local audio path')
    ap.add_argument('output', type=Path, help='New or empty directory')
    choice = ap.add_mutually_exclusive_group()
    choice.add_argument('--solo', action='store_true', help='Source is already isolated piano')
    choice.add_argument('--piano', type=Path, help='Use an aligned, higher quality external piano')
    ap.add_argument('--lead', type=Path, help='Aligned lead estimate to split from all vocals')
    ap.add_argument('--single-model', action='store_true', help='Transkun only, omit the Kong check')
    ap.add_argument('--kong', type=Path, default=Path('~/.cache/youtube-to-piano-midi/kong.pth'),
                    help='Kong checkpoint, downloaded if missing')
    ap.add_argument('--device', default='cpu', help='Demucs device, default cpu')
    args = ap.parse_args()
    if args.solo and args.lead:
        ap.error('A piano-only source does not have lead vocals.')
    return args


if __name__ == '__main__':
    run(parse())
