"""Two independent piano models. All internal times are seconds from the decoded start."""
import hashlib
import math
import subprocess
from pathlib import Path

import numpy as np
import soxr
import torch

KONG_URL = ('https://zenodo.org/api/records/4034264/files/'
            'CRNN_note_F1=0.9677_pedal_F1=0.9186.pth/content')


def checkpoint(path):
    """Check against the SHA256 of the verified Zenodo file before loading it."""
    if not path.is_file():
        path.parent.mkdir(parents=True, exist_ok=True)
        partial = path.with_suffix('.pth.part')
        subprocess.run(['curl', '-fLsS', '--connect-timeout', '20', '--max-time', '900',
                        '--retry', '2', '-o', str(partial), KONG_URL], check=True)
        verify_model(partial)
        partial.replace(path)
    verify_model(path)
    return path


def verify_model(path):
    with path.open('rb') as f:
        digest = hashlib.file_digest(f, 'sha256').hexdigest()
    if digest != 'c3fa9730725bf4a762f1c14bc80cd5986eacda01b026f5a4a2525cd607876141':
        raise ValueError(f'The checkpoint {path} does not match Zenodo record 4034264.')


def transkun_events(mono):
    import moduleconf
    import transkun
    prefix = Path(transkun.__file__).parent / 'pretrained' / '2.0'
    conf = moduleconf.parseFromFile(str(prefix)+'.conf')['Model']
    model = conf.module.TransKun(conf=conf.config)
    state = torch.load(str(prefix)+'.pt', weights_only=True, map_location='cpu')
    model.load_state_dict(state.get('best_state_dict', state.get('state_dict')), strict=True)
    model.eval()
    if model.fs != 44100:
        mono = soxr.resample(mono, 44100, model.fs, quality='VHQ')
    with torch.no_grad():
        events = model.transcribe(torch.from_numpy(mono[:, None]), discardSecondHalf=False)
    return sorted((float(e.start), float(e.end), int(e.pitch), int(e.velocity)) for e in events)


def kong_events(mono, weights):
    from piano_transcription_inference.models import Note_pedal
    from piano_transcription_inference.utilities import RegressionPostProcessor
    model = Note_pedal(100, 88)
    model.load_state_dict(torch.load(weights, map_location='cpu', weights_only=True)['model'],
                          strict=True)
    model.eval()
    x = soxr.resample(mono, 44100, 16000, quality='VHQ')
    # One gain for the entire inference pass keeps dynamics between phrases.
    x = x * min(8., .85 / max(float(abs(x).max()), 1e-7))
    frames = math.ceil(len(x) / 160)
    x = np.pad(x, (80000, 160000))
    weight = np.hanning(1001) ** .75
    norm = np.zeros(frames)
    output = {}
    with torch.no_grad():
        for first in range(-500, frames, 500):
            offset = (first+500)*160
            batch = model(torch.from_numpy(x[None, offset:offset+160000]))
            a, b = max(0, first), min(frames, first+1001)
            w = weight[a-first:b-first]
            norm[a:b] += w
            for key, matrix in batch.items():
                if key not in output:
                    output[key] = np.zeros((frames, matrix.shape[-1]), dtype=np.float32)
                output[key][a:b] += matrix[0, a-first:b-first].numpy()*w[:, None]
    if norm.min() <= 0:
        raise ValueError('Missing audio window')
    for arr in output.values():
        arr /= norm[:, None]
    decoder = RegressionPostProcessor(100, 88, .27, .3, .10, .20)
    notes, pedals = decoder.output_dict_to_midi_events(output)
    result = []
    for item in notes:
        a, b, n = float(item['onset_time']), float(item['offset_time']), int(item['midi_note'])
        k = min(frames-1, max(0, round(a*100)))
        strength = float(output['reg_onset_output'][k, n-21])
        result.append((a, b, n, int(item['velocity']), strength))
    for p in pedals or []:
        result.append((float(p['onset_time']), float(p['offset_time']), -64, 127, 1.))
    return sorted(result)


def combine(tk, kong, duration):
    """Associate one-to-one by key and actual onset. Never quantize whole chords together."""
    tk_notes = [x for x in tk if 21 <= x[2] <= 108]
    hi_notes = [x for x in kong if 21 <= x[2] <= 108]
    by_key = {}
    for j, (a, b, n, v, strength) in enumerate(hi_notes):
        by_key.setdefault(n, []).append((a, j))
    pairs = sorted((abs(a-t), i, j) for i, (a,b,n,v) in enumerate(tk_notes)
                   for t,j in by_key.get(n, []) if abs(a-t) <= .05)
    matched, used = {}, set()
    for _, i, j in pairs:
        if i not in matched and j not in used:
            matched[i] = j
            used.add(j)
    candidates = []
    for i, (a,b,n,v) in enumerate(tk_notes):
        label = 'Transkun'
        if i in matched:
            c,d,_,vel,strength = hi_notes[matched[i]]
            # Allow confident sub-frame attacks to refine the onset. Limit outliers.
            weight = strength / (1 + (abs(c-a)/.028)**2)
            a = (a+weight*c)/(1+weight)
            if abs(d-b) < .18:
                b = (b+weight*d)/(1+weight)
            v = round((v+weight*vel)/(1+weight))
            label = 'both models'
        candidates.append((a,b,n,v,label))
    for j,(a,b,n,v,strength) in enumerate(hi_notes):
        if j not in used and strength >= .76 and b-a >= .04:
            candidates.append((a,b,n,v,'Kong'))
    notes = []
    last = {}
    for a,b,n,v,label in sorted(candidates):
        a, b = max(0., a), min(duration, b)
        if b-a < .005:
            continue
        if n in last:
            prev = notes[last[n]]
            # Keep real fast repetitions. Flag ambiguous strikes for listening review.
            if a-prev[0] < .002:
                raise ValueError(f'Duplicate predictions at {a:.4f}s, key {n}. Review model events.')
            prev[1] = min(prev[1], a-.001)
        last[n] = len(notes)
        notes.append([a, b, n, min(127, max(1,v)), label])
    # Anchor the pedal to Transkun. Refine nearby boundaries independently with Kong.
    # Keep the original intervals in the evidence file for manual listening review.
    tk_pedals = [(a,b) for a,b,n,v in tk if n == -64]
    hi_pedals = [(a,b) for a,b,n,*_ in kong if n == -64]
    pedals = []
    for a,b in sorted(tk_pedals or hi_pedals):
        if tk_pedals and hi_pedals:
            c,d = min(hi_pedals, key=lambda r: abs(a-r[0])+abs(b-r[1]))
            if abs(c-a) <= .06:
                a = (a+c)/2
            if abs(d-b) <= .06:
                b = (b+d)/2
        a = max(0., a, pedals[-1][1]+.001 if pedals else 0.)
        b = min(duration,b)
        if b-a >= .005:
            pedals.append((a,b))
    return notes, pedals
