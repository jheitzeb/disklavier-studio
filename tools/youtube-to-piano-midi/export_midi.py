"""Export editable note and pedal tables as an expressive master and a Mark IV copy."""
import argparse
import csv
import math
from pathlib import Path

import mido

if __package__:
    from .mark_iv import make_lr, verify_pair
else:
    from mark_iv import make_lr, verify_pair


def key_name(n):
    return 'C Db D Eb E F Gb G Ab A Bb B'.split()[n % 12] + str(n // 12 - 1)


def save_tables(ref, notes, pedals):
    with (ref / 'Notes.csv').open('w', newline='') as f:
        writer = csv.writer(f)
        writer.writerow(['onset_seconds', 'release_seconds', 'pitch', 'midi_key', 'velocity', 'evidence'])
        for a, b, n, v, label in notes:
            writer.writerow([f'{a:.6f}', f'{b:.6f}', key_name(n), n, v, label])
    with (ref / 'Sustain.csv').open('w', newline='') as f:
        writer = csv.writer(f)
        writer.writerow(['down_seconds', 'up_seconds'])
        for a, b in pedals:
            writer.writerow([f'{a:.6f}', f'{b:.6f}'])


def read_tables(ref):
    with (ref / 'Notes.csv').open(newline='') as f:
        notes = sorted((float(row['onset_seconds']), float(row['release_seconds']),
                        int(row['midi_key']), int(row['velocity']))
                       for row in csv.DictReader(f))
    with (ref / 'Sustain.csv').open(newline='') as f:
        pedals = sorted((float(row['down_seconds']), float(row['up_seconds']))
                        for row in csv.DictReader(f))
    if not notes:
        raise ValueError('No piano attacks. Check the separation and input level.')
    for a, b, n, v in notes:
        if not (0 <= a < b and math.isfinite(b) and 21 <= n <= 108 and 1 <= v <= 127):
            raise ValueError(f'Bad note entry {(a,b,n,v)}')
    last = -1
    for a, b in pedals:
        if not (0 <= a < b and math.isfinite(b) and a >= last):
            raise ValueError(f'Invalid or overlapping pedal interval {(a,b)}')
        last = b
    return notes, pedals


def encode(notes, pedals, seconds, player):
    # 480000 microseconds per quarter gives exact 1 ms or 0.1 ms ticks.
    ppq = 480 if player else 4800
    rate = 1000 if player else 10000
    midi = mido.MidiFile(type=0 if player else 1, ticks_per_beat=ppq)
    tempo = midi.add_track()
    tempo.append(mido.MetaMessage('set_tempo', tempo=480000))
    track = tempo if player else midi.add_track()
    track.append(mido.MetaMessage('track_name', name='Piano'))
    track.append(mido.Message('program_change', channel=0, program=0))
    track.append(mido.Message('control_change', channel=0, control=64, value=0))
    events, next_on, expected, warnings = [], {}, [], []
    duration = round(seconds * rate)
    for a, b, n, v in reversed(notes):
        on = round(a * rate)
        release = round(b * rate)
        off = max(on + (53 if player else 1), release)
        if n in next_on:
            room = next_on[n] - on
            if room <= 1:
                raise ValueError(f'Duplicate key {n} at {a:.5f}s. Review Notes.csv.')
            gap = min(25, max(1, room // 3)) if player and room < 78 else (25 if player else 1)
            if player and room < 78:
                warnings.append(f'{key_name(n)} at {a:.4f}s repeats in {room} ms')
            off = min(off, next_on[n] - gap)
        off = min(off, duration)
        if off <= on:
            raise ValueError(f'Check duration or note at {a}s')
        next_on[n] = on
        expected.append((on, off, n, v))
        events.extend([(on, 3, mido.Message('note_on', note=n, velocity=v)),
                       (off, 0, mido.Message('note_off', note=n, velocity=64))])
    for a, b in pedals:
        start, end = round(a * rate), min(round(b * rate), duration)
        if end <= start:
            raise ValueError(f'Pedal interval too short or outside timeline at {a}s')
        for tick, value in ((start, 127), (end, 0)):
            events.append((tick, 2 if value else 1,
                           mido.Message('control_change', control=64, value=value)))
    pos = 0
    for tick, _, msg in sorted(events, key=lambda r: r[:2]):
        track.append(msg.copy(time=tick-pos))
        pos = tick
    track.append(mido.Message('control_change', control=64, value=0, time=duration-pos))
    track.append(mido.MetaMessage('end_of_track'))
    return midi, sorted(expected), rate, warnings


def verify(path, expected, pedals, rate, seconds):
    midi = mido.MidiFile(path)
    if (midi.type, midi.ticks_per_beat) != ((0, 480) if rate == 1000 else (1, 4800)):
        raise ValueError('Unexpected file format')
    keys, strikes, changes = {}, [], []
    now, down = 0.0, None
    for msg in midi:
        now += msg.time
        tick = round(now * rate)
        if msg.is_meta:
            continue
        if msg.channel != 0:
            raise ValueError('Expected piano channel 1')
        if msg.type == 'note_on' and msg.velocity:
            if msg.note in keys or not 21 <= msg.note <= 108:
                raise ValueError(f'Invalid or overlapping key {msg.note} at {now}')
            keys[msg.note] = (tick, msg.velocity)
        elif msg.type in ('note_on', 'note_off'):
            start, velocity = keys.pop(msg.note)
            if tick <= start:
                raise ValueError('Nonpositive note length')
            strikes.append((start, tick, msg.note, velocity))
        elif msg.type == 'control_change' and msg.control == 64:
            if msg.value >= 64:
                if down is not None:
                    raise ValueError('Duplicate sustain pedal down')
                down = tick
            elif down is not None:
                changes.append((down, tick))
                down = None
        elif msg.type != 'program_change' or msg.program != 0:
            raise ValueError(f'Unexpected MIDI event {msg}')
    goal = [(round(a*rate), min(round(b*rate), round(seconds*rate))) for a,b in pedals]
    if (keys or down is not None or sorted(strikes) != expected or changes != goal
            or round(now*rate) != round(seconds*rate)):
        raise ValueError(f'MIDI readback mismatch in {path}')


def export(folder, seconds, replace=False):
    ref = folder / 'Reference'
    notes, pedals = read_tables(ref)
    paths = [ref / 'Piano Master.mid', folder / 'PIANO.MID']
    hands = folder / 'PIANO-ym4.MID'
    if not replace and any(p.exists() for p in [*paths, hands]):
        raise FileExistsError('Choose a new folder or use --replace after checking the edits.')
    if not math.isfinite(seconds) or seconds <= 0 or max(b for a,b,*_ in notes+pedals) > seconds+.001:
        raise ValueError('Check source length and the last releases.')
    staged = []
    for mark, path in enumerate(paths):
        midi, expected, rate, warnings = encode(notes, pedals, seconds, mark)
        tmp = path.with_suffix('.mid.part')
        midi.save(tmp)
        verify(tmp, expected, pedals, rate, seconds)
        staged.append((tmp, path))
        maxerr = max(abs(a-round(a*rate)/rate)*1000 for a,*_ in notes)
        releases = {(start, key): end for start, end, key, _ in expected}
        adjusted = sum(abs(releases[round(a*rate), n]/rate - b) > .000600001
                       for a, b, n, _ in notes)
        print(f'{path.name} | {len(notes)} strikes | {len(pedals)} sustain intervals | '
              f'{maxerr:.3f} ms max onset rounding | {adjusted} releases changed over 0.6 ms')
        if warnings:
            print(f'Review {len(warnings)} rapid repeats. First examples', warnings[:6])
    source = mido.MidiFile(staged[-1][0])
    payload, counts = make_lr(source)
    tmp = hands.with_suffix('.MID.part')
    tmp.write_bytes(payload)
    verify_pair(source, mido.MidiFile(tmp))
    staged.append((tmp, hands))
    print(f'{hands.name} | {counts[0]} left | {counts[1]} right | verified')
    for tmp, path in staged:
        tmp.replace(path)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    parser.add_argument('--seconds', type=float, required=True, help='Full decoded duration including the tail')
    parser.add_argument('--replace', action='store_true', help='Replace the master, standard and -ym4 exports')
    args = parser.parse_args()
    export(args.folder, args.seconds, args.replace)
