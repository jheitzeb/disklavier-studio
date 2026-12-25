"""Derive a Disklavier Mark IV L/R playback file from the single-channel export."""
import argparse
import io
import re
import unicodedata
from pathlib import Path

import mido
import numpy as np


def hand_map(notes):
    """Find a moving break between two voices. Only grouping uses an attack window.

    The input is sorted (on tick, off tick, pitch, velocity) at 1 ms per tick.
    A Viterbi pass balances register, hand reach, wide intervals and voice continuity.
    Each state is the highest key assigned to the lower part at this instant.
    """
    groups = []
    for row in notes:
        if not groups or row[0] - groups[-1][0][0] > 44:
            groups.append([])
        groups[-1].append(row)
    if not groups:
        raise ValueError('The piano track is empty.')
    splits = np.arange(32, 86)
    jumps = np.abs(splits[:, None] - splits[None, :])
    register = ((splits - 59) / 14.) ** 2
    previous = []
    costs, history = register.copy(), []
    for group in groups:
        t = group[0][0]
        gap = t - previous[-1][0] if previous else 1000
        previous = [r for r in previous if t - r[0] < 390 or r[1] > t]
        # Compare the simultaneous notes and recent, still moving voices.
        local = .23 * register
        for _, _, n, _ in group:
            left = n <= splits
            local += np.where(left, max(0, n - 63) ** 2, max(0, 55 - n) ** 2) / 150.
        for j, (_, _, n, _) in enumerate(group):
            for onset, release, k, _ in previous + group[:j]:
                dt = max(0, t - onset)
                simultaneous = dt <= 44
                proximity = 1. if simultaneous else max(np.exp(-dt / 155.), .42 if release > t + 50 else 0.)
                distance = abs(k - n)
                apart = (splits >= min(n, k)) & (splits < max(n, k))
                if distance >= 9:
                    local += (~apart) * proximity * (min(9., (distance - 8) ** 2 / 14.))
                elif distance <= 6:
                    local += apart * proximity * (7 - distance) * (.135 if simultaneous else .22)
        movement = (.14 * jumps + .014 * jumps ** 2) / (1 + gap / 350.)
        options = costs[:, None] + movement
        history.append(options.argmin(axis=0))
        costs = options.min(axis=0) + local
        previous.extend(group)
    at = int(costs.argmin())
    result = {}
    for group, parent in zip(reversed(groups), reversed(history)):
        for a, b, n, v in group:
            result[a, n] = int(n > splits[at])
        at = parent[at]
    return result


def read_part(track, channel):
    """Check the piano program, key pairs, pedal stream and end marker."""
    playing, rows, pedal, program = {}, [], [], []
    tick = 0
    for ev in track:
        tick += ev.time
        if ev.is_meta:
            if ev.type not in ('set_tempo', 'track_name', 'end_of_track', 'instrument_name'):
                raise ValueError(f'Unsupported metadata {ev}')
            continue
        if getattr(ev, 'channel', None) != channel:
            raise ValueError(f'Unexpected event on piano part {channel + 1} at {tick}')
        if ev.type == 'note_on' and ev.velocity:
            if ev.note in playing or not 21 <= ev.note <= 108:
                raise ValueError(f'Invalid piano strike {ev.note} at {tick}')
            playing[ev.note] = tick, ev.velocity
        elif ev.type in ('note_on', 'note_off'):
            start, velocity = playing.pop(ev.note)
            if tick <= start:
                raise ValueError(f'Nonpositive duration for {ev.note}')
            rows.append((start, tick, ev.note, velocity))
        elif ev.type == 'control_change' and ev.control == 64 and ev.value in (0, 127):
            pedal.append((tick, ev.value))
        elif ev.type == 'program_change':
            program.append((tick, ev.program))
        else:
            raise ValueError(f'Unsupported message {ev}')
    if playing or not pedal or pedal[-1][1] or program != [(0, 0)]:
        raise ValueError('Expected a released piano part and piano program 0.')
    return sorted(rows), pedal, tick


def verify_pair(source, result):
    if (source.type, source.ticks_per_beat) != (0, 480) or len(source.tracks) != 1:
        raise ValueError('Use the standard 480 PPQ format 0 piano export as input.')
    if (result.type, result.ticks_per_beat, len(result.tracks)) != (1, 480, 3):
        raise ValueError('Expected a conductor track and two piano tracks.')
    for m in (source, result):
        tempos = [e.tempo for tr in m.tracks for e in tr if e.type == 'set_tempo']
        if tempos != [480000] or m.tracks[0][0].time != 0:
            raise ValueError('Unexpected timebase.')
    notes, sustain, end = read_part(source.tracks[0], 0)
    if any(not e.is_meta for e in result.tracks[0]) or sum(e.time for e in result.tracks[0]) != end:
        raise ValueError('Invalid conductor track.')
    combined, counts = [], []
    for channel, track in enumerate(result.tracks[1:]):
        rows, controls, ticks = read_part(track, channel)
        if controls != sustain or ticks != end:
            raise ValueError('Duration or pedal mismatch.')
        combined.extend(rows)
        counts.append(len(rows))
    if sorted(combined) != notes or abs(result.length - source.length) > .000001:
        raise ValueError('Pitches, attacks, releases, velocities or duration differ.')
    return tuple(counts)


def ascii_text(text):
    """Romanize credits and replace typographical punctuation in library copy."""
    text = unicodedata.normalize('NFKD', text).translate(str.maketrans({
        'ø': 'o', 'Ø': 'O', 'ð': 'd', 'Ð': 'D', 'þ': 'th', 'Þ': 'Th',
        'æ': 'ae', 'Æ': 'AE', 'œ': 'oe', 'Œ': 'OE', 'ß': 'ss', 'ẞ': 'SS',
        'ł': 'l', 'Ł': 'L', 'đ': 'd', 'Đ': 'D', 'ı': 'i', '&': ' and ',
        '’': "'", '‘': "'", 'ʼ': "'", '“': '"', '”': '"',
        '·': '-', '–': '-', 8212: '-', '…': '...',
    }))
    text = ''.join(ch for ch in text if not unicodedata.combining(ch))
    if not text.isascii():
        raise ValueError(f'Supply a romanized version of {text!r}.')
    return text


def ascii_words(text):
    """Keep MIDI text readable on players that disagree about text encodings."""
    words = re.sub('[^A-Za-z0-9]+', ' ', ascii_text(text).replace("'", '')).strip()
    if not words:
        raise ValueError('Supply at least one letter or number for each name.')
    return words


def make_lr(source):
    notes, controls, end = read_part(source.tracks[0], 0)
    hands = hand_map(notes)
    m = mido.MidiFile(type=1, ticks_per_beat=480)
    conductor = m.add_track()
    title, sep, artist = (source.tracks[0].name or 'Piano').partition(' - ')
    conductor.name = (delivery_names(artist, title)[0] if sep else ascii_words(title)) + '-ym4'
    conductor.append(mido.MetaMessage('set_tempo', tempo=480000))
    conductor.append(mido.MetaMessage('end_of_track', time=end))
    parts = [m.add_track('Left Hand'), m.add_track('Right Hand')]
    previous = [0, 0]
    active = {}
    now = 0
    for msg in source.tracks[0]:
        now += msg.time
        if msg.is_meta:
            continue
        if msg.type == 'note_on' and msg.velocity:
            targets = [hands[now, msg.note]]
            active[msg.note] = targets[0]
        elif msg.type in ('note_on', 'note_off'):
            targets = [active.pop(msg.note)]
        else:
            # The original piano has one damper pedal. Keep each hand playable alone.
            targets = [0, 1]
        for ch in targets:
            parts[ch].append(msg.copy(channel=ch, time=now - previous[ch]))
            previous[ch] = now
    for tr, prev in zip(parts, previous):
        tr.append(mido.MetaMessage('end_of_track', time=end - prev))
    buf = io.BytesIO()
    m.save(file=buf)
    buf.seek(0)
    counts = verify_pair(source, mido.MidiFile(file=buf))
    return buf.getvalue(), counts


def delivery_names(composer, title, take=None):
    """Keep the composer credit on the piano. Number duplicate files only."""
    title, composer = ascii_words(title), ascii_words(composer)
    if take is not None and (type(take) is not int or take < 2):
        raise ValueError('Use take 2 or higher for another recording of the same piece.')
    label = f'{title} - {composer}'
    stem = label if take is None else f'{title} {take} - {composer}'
    if len(stem + '-ym4.MID') > 255:
        raise ValueError('Choose a shorter credited name.')
    return stem, label


def named_pair(path, folder, composer, title, replace=False, take=None):
    """Package the original performance and L/R file with matching credits."""
    stem, label = delivery_names(composer, title, take)
    tracks = mido.MidiFile(path)
    tracks.tracks[0].name = label
    original = io.BytesIO()
    tracks.save(file=original)
    lr, counts = make_lr(tracks)
    pair = [(folder / (stem + '.MID'), original.getvalue()),
            (folder / (stem + '-ym4.MID'), lr)]
    for dest, payload in pair:
        if path.resolve() == dest.resolve():
            raise ValueError('Keep the input in the working folder.')
        if dest.exists() and not replace and dest.read_bytes() != payload:
            raise FileExistsError(dest)
    folder.mkdir(parents=True, exist_ok=True)
    for dest, payload in pair:
        dest.write_bytes(payload)
    standard, yamaha = [p for p, _ in pair]
    verify_pair(mido.MidiFile(standard), mido.MidiFile(yamaha))
    verify_pair(mido.MidiFile(path), mido.MidiFile(yamaha))
    print(f'{yamaha.name} | {counts[0]} left | {counts[1]} right | verified')
    return standard, yamaha


def convert(path, target=None, replace=False):
    if path.stem.lower().endswith('-ym4'):
        raise ValueError('Choose the unsuffixed file.')
    dest = target or path.with_name(path.stem + '-ym4.MID')
    if path.resolve() == dest.resolve():
        raise ValueError('Keep the original.')
    data, counts = make_lr(mido.MidiFile(path))
    if dest.exists() and not replace and dest.read_bytes() != data:
        raise FileExistsError(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    verify_pair(mido.MidiFile(path), mido.MidiFile(dest))
    print(f'{dest.name} | {counts[0]} left | {counts[1]} right | verified')
    return dest


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('files', nargs='+', type=Path)
    parser.add_argument('--composer', '--artist', dest='composer', help='Composer credit, without album or performer details')
    parser.add_argument('--take', type=int, help='Disambiguate another recording in the filename only')
    parser.add_argument('--title')
    parser.add_argument('--output', type=Path, help='Destination for the credited pair')
    parser.add_argument('--replace', action='store_true', help='Rebuild the derived exports')
    args = parser.parse_args()
    if any((args.composer, args.title, args.output)) or args.take is not None:
        if not all((args.composer, args.title, args.output)) or len(args.files) != 1:
            parser.error('Use one input file with --composer, --title and --output.')
        named_pair(args.files[0], args.output, args.composer, args.title, args.replace, args.take)
    else:
        for path in args.files:
            convert(path, replace=args.replace)
