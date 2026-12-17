"""Synthetic dance tracks with known tempo, grid, key and loudness for analysis tests."""
import numpy as np

A4 = 440.0
CHORDS = {  # pitch classes, root first (C=0)
    'Am': (9, 0, 4), 'Dm': (2, 5, 9), 'E': (4, 8, 11), 'C': (0, 4, 7), 'F': (5, 9, 0), 'G': (7, 11, 2),
    'Fm': (5, 8, 0), 'D': (2, 6, 9), 'Bbm': (10, 1, 5), 'C7': (0, 4, 7, 10), 'Ebm': (3, 6, 10),
}

def _freq(pc, octave):
    return A4 * 2 ** ((pc + 12 * (octave + 1) - 69) / 12)

def _kick(sr):
    t = np.arange(int(0.3 * sr)) / sr
    f = 50 + 100 * np.exp(-t / 0.03)
    return np.sin(2 * np.pi * np.cumsum(f) / sr) * np.exp(-t / 0.12)

def _hat(sr, rng):
    t = np.arange(int(0.06 * sr)) / sr
    return np.diff(rng.standard_normal(len(t) + 1)) * np.exp(-t / 0.02)

def _note(freq, n, sr, partials=6):
    t = np.arange(n) / sr
    env = np.minimum(1, t / 0.01) * np.minimum(1, (n / sr - t) / 0.02)
    return env * sum(np.sin(2 * np.pi * k * freq * t) / k for k in range(1, partials + 1) if k * freq < sr / 2)

def _rumble(sr):
    t = np.arange(int(0.2 * sr)) / sr
    return np.sin(2 * np.pi * 45 * t) * np.exp(-t / 0.08) * np.minimum(1, t / 0.01)

def track(bpm=124.0, bars=32, offset=0.25, progression=('Am', 'Dm', 'E', 'Am'), sr=22050, hats=0.6, seed=1,
          rumble=0.0):
    """Silence until `offset`, then bar 1. Drums from bar 1, harmony from bar 9 (a section change).
    `rumble`: a sub-bass swell a sixteenth before every kick, as in much techno."""
    rng = np.random.default_rng(seed)
    p = 60 / bpm
    y = np.zeros(int((offset + bars * 4 * p + 0.5) * sr))
    kick, bar_len = _kick(sr), int(4 * p * sr)
    def add(sig, t):
        i = int(round(t * sr)); j = min(len(y), i + len(sig))
        if i < len(y): y[i:j] += sig[:j - i]
    for b in range(bars * 4):
        t = offset + b * p
        add(0.8 * kick, t)
        if hats: add(hats * _hat(sr, rng), t + p / 2)
        if rumble and t - p / 4 >= 0: add(rumble * _rumble(sr), t - p / 4)
    for bar in range(8, bars):
        chord = CHORDS[progression[bar % len(progression)]]
        t = offset + bar * 4 * p
        for pc in chord: add(0.06 * _note(_freq(pc, 4), bar_len, sr), t)
        add(0.12 * _note(_freq(chord[0], 2), bar_len, sr, 3), t)
    y /= max(1.0, np.abs(y).max() / 0.9)
    return np.stack([y, y], 1).astype(np.float32)

def sine(freq=997.0, seconds=10.0, amplitude=0.1, channels=2, sr=22050):
    t = np.arange(int(seconds * sr)) / sr
    y = (amplitude * np.sin(2 * np.pi * freq * t)).astype(np.float32)
    return np.stack([y] * channels, 1)
