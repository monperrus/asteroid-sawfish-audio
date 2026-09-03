#!/usr/bin/env python3
"""Generate the Tetris theme (Korobeiniki) as a chiptune WAV, stdlib only.

Writes tetris.wav (44.1 kHz, 16-bit stereo, ~27 s): square-wave lead over a
square-wave bass, which is what a smartwatch speaker reproduces best.
"""
import math, struct, wave

SR = 44100
BPM = 144
EIGHTH = 30.0 / BPM          # seconds per eighth note

NAMES = {'C': 0, 'C#': 1, 'D': 2, 'D#': 3, 'E': 4, 'F': 5,
         'F#': 6, 'G': 7, 'G#': 8, 'A': 9, 'A#': 10, 'B': 11}


def freq(name):
    if name is None:
        return 0.0
    n, octave = name[:-1], int(name[-1])
    return 440.0 * (2.0 ** ((NAMES[n] + 12 * (octave - 4) - 9) / 12.0))


# (note, duration in eighth notes)
MELODY = [
    ('E5', 4), ('B4', 2), ('C5', 2), ('D5', 4), ('C5', 2), ('B4', 2),
    ('A4', 4), ('A4', 2), ('C5', 2), ('E5', 4), ('D5', 2), ('C5', 2),
    ('B4', 6), ('C5', 2), ('D5', 4), ('E5', 4),
    ('C5', 4), ('A4', 4), ('A4', 4), (None, 4),
    ('D5', 6), ('F5', 2), ('A5', 4), ('G5', 2), ('F5', 2),
    ('E5', 6), ('C5', 2), ('E5', 4), ('D5', 2), ('C5', 2),
    ('B4', 4), ('B4', 2), ('C5', 2), ('D5', 4), ('E5', 4),
    ('C5', 4), ('A4', 4), ('A4', 4), (None, 4),
]
BASS = [
    ('A2', 4), ('A3', 4), ('A2', 4), ('A3', 4),
    ('A2', 4), ('A3', 4), ('A2', 4), ('A3', 4),
    ('E2', 4), ('E3', 4), ('A2', 4), ('A3', 4),
    ('A2', 4), ('E3', 4), ('A2', 4), ('A3', 4),
    ('D3', 4), ('D2', 4), ('D3', 4), ('A2', 4),
    ('C3', 4), ('C2', 4), ('G2', 4), ('G3', 4),
    ('E2', 4), ('E3', 4), ('A2', 4), ('A3', 4),
    ('A2', 4), ('E3', 4), ('A2', 4), ('A3', 4),
]


def render(seq, amp, duty, decay):
    out = []
    for note, dur in seq:
        n = int(dur * EIGHTH * SR)
        f = freq(note)
        gate = int(n * 0.90)                      # short gap articulates notes
        for i in range(n):
            if f <= 0 or i >= gate:
                out.append(0.0)
                continue
            t = i / SR
            env = math.exp(-decay * t)
            if i < 120:                           # tiny attack, avoids clicks
                env *= i / 120.0
            release = (gate - i) / 120.0
            if release < 1.0:
                env *= max(release, 0.0)
            out.append(amp * env * (1.0 if (t * f) % 1.0 < duty else -1.0))
    return out


lead = render(MELODY, 0.42, 0.50, 1.6)
bass = render(BASS, 0.26, 0.25, 2.2)
n = max(len(lead), len(bass))
lead += [0.0] * (n - len(lead))
bass += [0.0] * (n - len(bass))

frames = bytearray()
for i in range(n):
    v = int(max(-1.0, min(1.0, lead[i] + bass[i])) * 26000)
    frames += struct.pack('<hh', v, v)

with wave.open('tetris.wav', 'wb') as w:
    w.setnchannels(2)
    w.setsampwidth(2)
    w.setframerate(SR)
    w.writeframes(bytes(frames))
print("tetris.wav  %.2f s" % (n / SR))
