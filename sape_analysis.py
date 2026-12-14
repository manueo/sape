"""SAPE track analysis: tempo, beatgrid, key, loudness, 3-band waveform and auto cue.

The scope matches what Engine Prime computes before a USB export. Algorithms and
storage are SAPE's own. Requires numpy; FFmpeg decodes the audio. Everything runs
locally, nothing is uploaded.
"""
import base64, contextlib, math, os, re, shutil, subprocess, zlib
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

try:
    import numpy as np
except ImportError:  # the library works without analysis
    np = None

VERSION = 1
SR = 22050            # analysis sample rate
HOP = 128             # 5.8 ms per spectral frame
NFFT = 1024
OVERVIEW = 1024       # columns of the overview waveform
# Same ranges Engine Prime offers; None searches 60-200 BPM with a prior around 120.
BPM_RANGES = {'auto': None, '58-115': (58, 115), '68-135': (68, 135), '78-155': (78, 155),
              '88-175': (88, 175), '98-195': (98, 195)}

MAJOR = ['C', 'Db', 'D', 'Eb', 'E', 'F', 'F#', 'G', 'Ab', 'A', 'Bb', 'B']
MINOR = ['Cm', 'C#m', 'Dm', 'Ebm', 'Em', 'Fm', 'F#m', 'Gm', 'G#m', 'Am', 'Bbm', 'Bm']
# Temperley (2007), Kostka-Payne corpus.
PROFILE_MAJOR = [0.748, 0.060, 0.488, 0.082, 0.670, 0.460, 0.096, 0.715, 0.104, 0.366, 0.057, 0.400]
PROFILE_MINOR = [0.712, 0.084, 0.474, 0.618, 0.049, 0.460, 0.105, 0.747, 0.404, 0.067, 0.133, 0.330]
# ITU-R BS.1770 K-weighting, biquads at 48 kHz (evaluated as frequency response).
K_FILTERS = (([1.53512485958697, -2.69169618940638, 1.19839281085285], [1.0, -1.69065929318241, 0.73248077421585]),
             ([1.0, -2.0, 1.0], [1.0, -1.99004745483398, 0.99007225036621]))
# Spectral-flux peaks lead the transient by ~7 ms (the window sees it early); measured on synthetic kicks.
ONSET_LAG = -0.007
TEMPO_WINDOW = 600    # seconds used for tempo/phase
LONG_TRACK = 1200     # longer files are decoded mono to bound memory


# ---------- key notation ----------

def key_name(index):
    if index is None: return ''
    return MAJOR[index] if index < 12 else MINOR[index - 12]

def camelot(index):
    """0-11 major by pitch class (C=0), 12-23 minor. Am -> 8A, C -> 8B."""
    if index is None: return ''
    minor = index >= 12
    pc = (index - 12 + 3) % 12 if minor else index   # minor keys use their relative major
    return f'{(pc * 7 + 7) % 12 + 1}{"A" if minor else "B"}'

_PC = {'C': 0, 'D': 2, 'E': 4, 'F': 5, 'G': 7, 'A': 9, 'B': 11}

def parse_key(text):
    """Key index from tag or user text: 'Am', 'F#m', 'Bb', 'A minor', '8A', '10B'."""
    s = str(text or '').strip()
    m = re.fullmatch(r'(1[0-2]|[1-9])\s*([ABab])', s)
    if m:
        num, minor = int(m[1]), m[2].upper() == 'A'
        pc = ((num - 1 - 7) * 7) % 12           # inverse of camelot()
        return (pc - 3) % 12 + 12 if minor else pc
    m = re.fullmatch(r'([A-Ga-g])\s*([#b♯♭]?)\s*(m|min|minor|moll|maj|major|dur)?', s, re.I)
    if not m: return None
    pc = _PC[m[1].upper()] + {'#': 1, '♯': 1, 'b': -1, '♭': -1}.get(m[2], 0)
    minor = (m[3] or '').lower() in ('m', 'min', 'minor', 'moll')
    return pc % 12 + (12 if minor else 0)


# ---------- decoding ----------

def available():
    return np is not None and shutil.which('ffmpeg') is not None

def missing_reason():
    if np is None: return 'numpy fehlt (pip install -r requirements.txt).'
    if not shutil.which('ffmpeg'): return 'FFmpeg fehlt (brew install ffmpeg).'
    return ''

def decode(path, channels=None, sr=SR):
    """Float32 samples, shape (n, 1|2). Mono files stay mono (loudness depends on it)."""
    ac = 1 if channels == 1 else 2
    cmd = ['ffmpeg', '-nostdin', '-v', 'error', '-i', str(path), '-map', '0:a:0', '-vn',
           '-ac', str(ac), '-ar', str(sr), '-f', 'f32le', '-']
    r = subprocess.run(cmd, capture_output=True, timeout=900)
    if r.returncode:
        raise ValueError('FFmpeg: ' + r.stderr.decode('utf-8', 'replace').strip()[-300:])
    x = np.frombuffer(r.stdout, dtype='<f4')
    x = x[:len(x) // ac * ac].reshape(-1, ac)
    if not len(x): raise ValueError('Keine Audiodaten.')
    return x


# ---------- helpers ----------

def _frames(y, n_fft, hop, center=True):
    if center: y = np.pad(y, (n_fft // 2, n_fft // 2))
    if len(y) < n_fft: y = np.pad(y, (0, n_fft - len(y)))
    n = 1 + (len(y) - n_fft) // hop
    return np.lib.stride_tricks.as_strided(y, (n, n_fft), (y.strides[0] * hop, y.strides[0]), writeable=False)

def _moving_mean(x, width):
    w = max(1, int(width)) // 2
    c = np.concatenate([[0.0], np.cumsum(x, dtype=np.float64)])
    i = np.arange(len(x))
    lo, hi = np.clip(i - w, 0, len(x)), np.clip(i + w + 1, 0, len(x))
    return (c[hi] - c[lo]) / (hi - lo)

def _smooth(x):
    k = np.array([1, 4, 6, 4, 1], np.float64) / 16
    return np.convolve(x, k, mode='same')

def _normalize_onset(o, fps):
    o = o.astype(np.float64)
    o = np.maximum(o - _moving_mean(o, fps * 0.5), 0)
    o = _smooth(o)
    s = o.std()
    return o / s if s > 0 else o


# ---------- spectral pass ----------

def _spectral(y, sr):
    """Per frame: 3-band amplitude (low/mid/high), full and low-band spectral flux."""
    frames = _frames(y, NFFT, HOP)
    n = len(frames)
    win = np.hanning(NFFT).astype(np.float32)
    freqs = np.fft.rfftfreq(NFFT, 1 / sr)
    edges = np.geomspace(30, sr / 2, 25)
    band = np.searchsorted(edges, freqs, side='right') - 1
    groups = [(np.where(band == b)[0], edges[b + 1]) for b in range(24)]
    groups = [(g, top) for g, top in groups if len(g)]
    M = np.zeros((len(freqs), len(groups)), np.float32)
    for j, (g, _) in enumerate(groups): M[g, j] = 1 / len(g)
    low = np.array([top <= 170 for _, top in groups])
    W = np.stack([(freqs >= a) & (freqs < b) for a, b in ((20, 200), (200, 2000), (2000, sr))], 1).astype(np.float32)
    wave = np.empty((n, 3), np.float32)
    flux = np.empty(n, np.float32)
    flux_low = np.empty(n, np.float32)
    prev, scale = None, 4.0 / NFFT
    for s in range(0, n, 4096):
        X = np.abs(np.fft.rfft(frames[s:s + 4096] * win, axis=1)).astype(np.float32) * scale
        e = s + len(X)
        wave[s:e] = np.sqrt((X * X) @ W)
        B = np.log1p(100 * (X @ M))
        D = np.diff(B, axis=0, prepend=B[:1] if prev is None else prev)
        np.maximum(D, 0, out=D)
        flux[s:e] = D.sum(1)
        flux_low[s:e] = D[:, low].sum(1)
        prev = B[-1:]
    return wave, flux, flux_low


# ---------- tempo and beatgrid ----------

def _prior(bpm):
    # Log-normal around 100 BPM, sigma 0.7 octaves. The harmonic periodicity score grows with tempo
    # (hats count as beats), so the prior has to pull back harder than the usual 120/1-octave.
    return np.exp(-0.5 * (np.log2(np.asarray(bpm, np.float64) / 100) / 0.7) ** 2)

def _candidates(o, fps, lo, hi):
    """ACF peaks and their 2x, 1/2, 3/2, 2/3 relatives. The ACF alone often prefers 2/3 or 1/2 tempo."""
    n = len(o)
    nfft = 1 << (2 * n - 1).bit_length()
    F = np.fft.rfft(o - o.mean(), nfft)
    acf = np.fft.irfft(F * np.conj(F), nfft)[:int(fps * 60 / 40) + 4]
    if acf[0] <= 0: return []
    bpms = np.arange(40, 300, 0.25)
    v = np.interp(fps * 60 / bpms, np.arange(len(acf)), acf / acf[0])
    peaks = [j for j in range(1, len(v) - 1) if v[j] > v[j - 1] and v[j] >= v[j + 1] and v[j] > 0]
    peaks.sort(key=lambda j: -v[j] * _prior(bpms[j]))
    out = []
    for j in peaks[:6]:
        for m in (1, 2, 0.5, 1.5, 2 / 3):
            b = bpms[j] * m
            if lo <= b <= hi and all(abs(b - x) > 0.01 * x for x in out): out.append(float(b))
    return out

def _periodicity(o, fps, bpms, window=None):
    """Strength of the beat frequency and its 2nd/4th harmonic. With `window` (seconds) the
    magnitudes of overlapping windows are summed, which tolerates drifting live tempo."""
    t = np.arange(len(o)) / fps
    seg = int(window * fps) if window else len(o)
    starts = range(0, max(1, len(o) - seg + 1), max(1, seg // 2)) if window else [0]
    out = np.zeros(len(bpms))
    for j in range(0, len(bpms), 16):
        f = np.asarray(bpms[j:j + 16], np.float64)[:, None] / 60
        e1 = np.exp(-2j * np.pi * f * t)
        e2 = e1 * e1
        e4 = e2 * e2
        for a in starts:
            sl, oo = slice(a, a + seg), o[a:a + seg]
            out[j:j + 16] += np.abs(e1[:, sl] @ oo) + 0.5 * np.abs(e2[:, sl] @ oo) + 0.25 * np.abs(e4[:, sl] @ oo)
    return out

def _tempo(o, fps, lo, hi):
    m = len(o) // 2 * 2                   # half rate is plenty for 4x 200 BPM
    o2, fps2 = o[:m].reshape(-1, 2).sum(1), fps / 2
    best = None
    for c in _candidates(o, fps, lo, hi):
        grid = np.arange(max(lo, c * 0.985), min(hi, c * 1.015) + 1e-9, 0.02)
        if not len(grid): continue
        s = _periodicity(o2, fps2, grid, window=20)
        i = int(np.argmax(s))
        score = s[i] * _prior(grid[i])
        if best is None or score > best[0]: best = (score, float(grid[i]))
    if not best: return None
    bpm = best[1]
    # Precise value from the whole track; kept only if it agrees (it does not for drifting live tempo).
    c = np.arange(bpm - 0.06, bpm + 0.06, 0.001)
    s = _periodicity(o2, fps2, c)
    i = int(np.argmax(s))
    if abs(c[i] - bpm) < 0.055: bpm = float(c[i])
    top = _periodicity(o2, fps2, [bpm])[0]
    # Productions are mostly at integer (or half) tempo; snap when that fits the audio as well.
    for r in (round(bpm), round(bpm * 2) / 2):
        if abs(bpm - r) <= 0.05 and _periodicity(o2, fps2, [r])[0] >= 0.985 * top: return float(r)
    return bpm

def _phase_strength(o, fps, bpm):
    t = np.arange(len(o)) / fps
    c = np.sum(o * np.exp(-2j * np.pi * bpm / 60 * t))
    return c, abs(c) / max(o.sum(), 1e-12)

def _align(o, fps, p, t0, span):
    """Shift t0 within +-span so that the grid sits on the onset peaks of o."""
    beats = np.arange(int(len(o) / fps / p) + 2) * p
    d = np.linspace(-span, span, 129)[:, None]
    vals = np.interp((t0 + d + beats) * fps, np.arange(len(o)), o, left=0, right=0).sum(1)
    return t0 + d[int(np.argmax(vals)), 0]

def _beat_phase(o, fps, bpm, c, attack=None):
    """Time of the first beat in [0, period). `o` finds the beat (kicks), `attack` (full band)
    then pulls the grid onto the transient: kick bass energy peaks ~20 ms after the click."""
    p = 60 / bpm
    t0 = _align(o, fps, p, (-np.angle(c) / (2 * np.pi * bpm / 60)) % p, p / 8)
    if attack is not None: t0 = _align(attack, fps, p, t0, p / 12)
    return float((t0 - ONSET_LAG) % p)

def _downbeat(wave, fps, t0, p, duration):
    """Which of the four beat phases starts a bar: sections in dance music change on beat 1."""
    nb = int((duration - t0) / p)
    if nb < 8: return 0
    i = np.arange(nb)
    a = np.clip(((t0 + i * p) * fps).astype(int), 0, len(wave) - 1)
    b = np.clip(((t0 + (i + 1) * p) * fps).astype(int), 1, len(wave))
    cs = np.vstack([np.zeros((1, 3)), np.cumsum(wave, 0, dtype=np.float64)])
    E = (cs[b] - cs[a]) / np.maximum(b - a, 1)[:, None]
    L = np.log10(E + 1e-4)
    L = np.vstack([np.full((1, 3), -4.0), L])               # silence before the track
    nov = np.clip(np.diff(L, axis=0), 0, 1).sum(1)
    bar = np.zeros(nb)
    for k in range(nb):
        before, after = L[max(1, k - 3):k + 1], L[k + 1:k + 5]
        if len(after): bar[k] = np.clip(after.mean(0) - (before.mean(0) if len(before) else -4), 0, 1).sum()
    score = nov + bar
    return int(np.argmax([score[ph::4].sum() for ph in range(4)]))

def _tempo_grid(wave, flux, flux_low, fps, duration, bpm_range):
    if duration < 8: return None
    lim = int(TEMPO_WINDOW * fps)        # constant tempo is assumed; long mixes would only cost memory
    o_full, o_low = _normalize_onset(flux[:lim], fps), _normalize_onset(flux_low[:lim], fps)
    o_tempo = o_full + o_low
    lo, hi = bpm_range or (60, 200)
    bpm = _tempo(o_tempo, fps, lo, hi)
    if not bpm: return None
    # Kicks define the beat in dance music; offbeat hats would pull a full-band phase by half a beat.
    c_low, s_low = _phase_strength(o_low, fps, bpm)
    c_full, s_full = _phase_strength(o_full, fps, bpm)
    o_phase, c = (o_low, c_low) if s_low >= 0.6 * s_full else (o_full, c_full)
    p = 60 / bpm
    t0 = _beat_phase(o_phase, fps, bpm, c, o_full if o_phase is o_low else None)
    if t0 > p - 0.03: t0 -= p            # a beat right at 0:00 must not wrap to the end of the period
    grid_start = t0 + _downbeat(wave, fps, t0, p, duration) * p
    return {'bpm': round(bpm, 3), 'grid_start': round(grid_start, 4),
            'bpm_confidence': round(float(max(s_low, s_full)), 3)}


# ---------- key ----------

def _chroma(y, sr):
    """Pitch-class profile close to HPCP: whitened spectral peaks (top 60 per frame, 25-3500 Hz),
    each also credited to its 2nd-4th subharmonic, frames normalized before summing."""
    n_fft, hop = 8192, 4096
    frames = _frames(y, n_fft, hop)
    win = np.hanning(n_fft).astype(np.float32)
    freqs = np.fft.rfftfreq(n_fft, 1 / sr)
    sel = np.where((freqs >= 25) & (freqs <= 3500))[0]
    f = freqs[sel]
    nb = len(freqs)
    idx = np.arange(nb)
    lo_i, hi_i = np.clip(idx - 20, 0, nb - 1), np.clip(idx + 20, 0, nb - 1)
    peaks = []
    for s in range(0, len(frames), 128):
        X = np.abs(np.fft.rfft(frames[s:s + 128] * win, axis=1))
        c = np.cumsum(X, 1)
        env = ((c[:, hi_i] - c[:, lo_i]) / (hi_i - lo_i))[:, sel]          # local spectral envelope
        Xs = X[:, sel[0] - 1:sel[-1] + 2]
        mid = Xs[:, 1:-1]
        v = np.where((mid > Xs[:, :-2]) & (mid >= Xs[:, 2:]), mid / np.maximum(env, 1e-9), 0)
        if v.shape[1] > 60:
            v = np.where(v >= -np.partition(-v, 59, axis=1)[:, 59:60], v, 0)
        peaks.append(v)
    V = np.vstack(peaks) if peaks else np.zeros((0, len(sel)))
    # global tuning offset (semitones) from the peak positions, then pitch classes
    midi = 69 + 12 * np.log2(f / 440)
    frac = midi - np.round(midi)
    tuning = float(np.angle(np.sum(V.sum(0) * np.exp(2j * np.pi * frac))) / (2 * np.pi))
    C = np.zeros((len(V), 12))
    for h in range(1, 5):                                      # subharmonic credit, weight 0.6^(h-1)
        pitch = 69 + 12 * np.log2(f / h / 440) - tuning
        near = np.round(pitch)
        w = np.cos(np.pi * (pitch - near)) ** 2 * 0.6 ** (h - 1)
        pcs = near.astype(int) % 12
        for k in range(12):
            m = pcs == k
            if m.any(): C[:, k] += V[:, m] @ w[m]
    C /= np.maximum(C.max(1, keepdims=True), 1e-12)
    return C.sum(0), tuning

def _key(chroma):
    if chroma.std() <= 1e-9: return None, 0.0
    scores = []
    for offset, prof in ((0, PROFILE_MAJOR), (12, PROFILE_MINOR)):
        for k in range(12):
            scores.append((float(np.corrcoef(chroma, np.roll(prof, k))[0, 1]), offset + k))
    scores.sort(reverse=True)
    return scores[0][1], round(scores[0][0] - scores[1][0], 3)


# ---------- loudness ----------

def _kweight_power(freqs):
    z = np.exp(-2j * np.pi * freqs / 48000)
    h = np.ones(len(freqs), complex)
    for b, a in K_FILTERS:
        h *= (b[0] + b[1] * z + b[2] * z * z) / (a[0] + a[1] * z + a[2] * z * z)
    return np.abs(h) ** 2

def loudness(x, sr):
    """Integrated loudness (LUFS) per BS.1770 gating; K-weighting applied in the frequency domain."""
    blk = int(round(0.4 * sr)); hop = blk // 4
    if len(x) < blk: x = np.pad(x, ((0, blk - len(x)), (0, 0)))
    w = _kweight_power(np.fft.rfftfreq(blk, 1 / sr))
    w[1:] *= 2
    if blk % 2 == 0: w[-1] /= 2
    w /= blk * blk                                           # Parseval: mean square per block
    z = 0
    for ch in range(x.shape[1]):
        fr = _frames(np.ascontiguousarray(x[:, ch]), blk, hop, center=False)
        z = z + np.concatenate([(np.abs(np.fft.rfft(fr[s:s + 256], axis=1)) ** 2) @ w for s in range(0, len(fr), 256)])
    lk = -0.691 + 10 * np.log10(np.maximum(z, 1e-20))
    g = lk > -70
    if not g.any(): return None
    rel = -0.691 + 10 * np.log10(z[g].mean()) - 10
    g &= lk > rel
    return round(float(-0.691 + 10 * np.log10(z[g].mean())), 2)


# ---------- waveform, cue ----------

def _waveforms(wave):
    ref = np.percentile(wave, 99.5, axis=0)
    ref[ref <= 1e-9] = 1
    w = np.clip(wave / ref, 0, 1)
    m = len(w) // 2 * 2
    detail = w[:m].reshape(-1, 2, 3).max(1) if m else w
    edges = np.linspace(0, len(w), OVERVIEW + 1).astype(int)[:-1]
    overview = np.maximum.reduceat(w, edges, axis=0)
    u8 = lambda a: np.round(a * 255).astype(np.uint8).tobytes()
    return u8(overview), zlib.compress(u8(detail), 6)

def _first_sound(y, sr):
    n = int(sr * 0.01)
    m = len(y) // n * n
    if not m: return 0.0
    rms = np.sqrt((y[:m].reshape(-1, n).astype(np.float64) ** 2).mean(1))
    thr = max(0.001, 0.02 * float(np.percentile(rms, 95)))
    hit = np.where(rms > thr)[0]
    return float(hit[0] * n / sr) if len(hit) else 0.0


# ---------- entry points ----------

def analyze_signal(x, sr=SR, bpm_range=None):
    x = np.asarray(x, np.float32)
    if x.ndim == 1: x = x[:, None]
    y = np.ascontiguousarray(x.mean(1))
    duration = len(y) / sr
    fps = sr / HOP
    wave, flux, flux_low = _spectral(y, sr)
    grid = _tempo_grid(wave, flux, flux_low, fps, duration, bpm_range)
    key, key_conf = _key(_chroma(y, sr)[0])
    first = _first_sound(y, sr)
    cue = first
    if grid:
        p = 60 / grid['bpm']
        cue = grid['grid_start'] + math.ceil((first - 0.03 - grid['grid_start']) / p) * p
        cue = max(0.0, cue)
    peak = float(np.abs(x).max()) if len(x) else 0
    overview, detail = _waveforms(wave)
    return {'version': VERSION, 'duration': round(duration, 3),
            'bpm': grid['bpm'] if grid else None, 'bpm_confidence': grid['bpm_confidence'] if grid else 0.0,
            'grid_start': grid['grid_start'] if grid else None,
            'key': key, 'key_confidence': key_conf,
            'lufs': loudness(x, sr), 'peak_db': round(20 * math.log10(peak), 2) if peak > 0 else None,
            'first_sound': round(first, 4), 'cue': round(cue, 4),
            'overview': overview, 'detail': detail, 'detail_fps': fps / 2}

def analyze_file(path, channels=None, bpm_range=None, duration=None):
    if duration and duration > LONG_TRACK: channels = 1
    return analyze_signal(decode(path, channels), SR, bpm_range)


# ---------- library integration ----------

def store(db, track, r):
    db.execute("""INSERT OR REPLACE INTO analysis(track_id,version,fingerprint,analyzed,bpm,bpm_confidence,grid_start,
                  key_index,key_confidence,lufs,peak_db,first_sound,cue,duration,overview,detail,detail_fps)
                  VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
               (track['id'], r['version'], track['fingerprint'], datetime.now(timezone.utc).isoformat(timespec='seconds'),
                r['bpm'], r['bpm_confidence'], r['grid_start'], r['key'], r['key_confidence'], r['lufs'], r['peak_db'],
                r['first_sound'], r['cue'], r['duration'], r['overview'], r['detail'], r['detail_fps']))
    # Explicit analysis replaces BPM/key in the library; values it could not determine stay.
    db.execute('UPDATE tracks SET bpm=?, musical_key=?, duration=COALESCE(duration,?) WHERE id=?',
               (round(r['bpm'], 2) if r['bpm'] else track['bpm'],
                key_name(r['key']) if r['key'] is not None else track['musical_key'], r['duration'], track['id']))

def analyze_tracks(db, ids, bpm_range=None, progress=None, workers=None, lock=None, stop=None):
    """Decoding and analysis run in parallel threads; only storing a result takes `lock`."""
    if not available(): raise ValueError('Analyse nicht verfügbar: ' + missing_reason())
    tracks = [dict(t) for t in (db.execute('SELECT * FROM tracks WHERE id=?', (int(i),)).fetchone() for i in ids) if t]
    workers = workers or max(1, min(4, (os.cpu_count() or 2) // 2))
    done, errors = 0, []

    def work(t):
        if not Path(t['path']).is_file(): raise ValueError('Datei fehlt.')
        return analyze_file(t['path'], t['channels'], bpm_range, t['duration'])

    with ThreadPoolExecutor(workers) as pool:
        futures = {pool.submit(work, t): t for t in tracks}
        for f in as_completed(futures):
            if stop is not None and stop.is_set():
                for g in futures: g.cancel()
                errors.append('Abgebrochen.')
                break
            t = futures[f]
            try:
                r = f.result()
                with lock or contextlib.nullcontext():
                    store(db, t, r); db.commit()
                done += 1
            except Exception as e:
                errors.append(f"{t['title']}: {e}")
            if progress: progress(done + len(errors), len(tracks))
    return {'analyzed': done, 'errors': errors}

def waveform(row):
    """Analysis for drawing: overview and detail as bytes (3 per column/frame: low, mid, high)."""
    return {'bpm': row['bpm'], 'grid_start': row['grid_start'], 'cue': row['cue'], 'duration': row['duration'],
            'lufs': row['lufs'], 'key': key_name(row['key_index']), 'camelot': camelot(row['key_index']),
            'overview': row['overview'] or b'', 'detail': zlib.decompress(row['detail']) if row['detail'] else b'',
            'detail_fps': row['detail_fps'] or 0.0}

def summary(row):
    """JSON-safe analysis for the UI (overview waveform as base64, 3 bytes per column: low/mid/high)."""
    return {'bpm': row['bpm'], 'grid_start': row['grid_start'], 'cue': row['cue'], 'first_sound': row['first_sound'],
            'duration': row['duration'], 'lufs': row['lufs'], 'peak_db': row['peak_db'],
            'key': key_name(row['key_index']), 'camelot': camelot(row['key_index']),
            'bpm_confidence': row['bpm_confidence'], 'key_confidence': row['key_confidence'],
            'overview': base64.b64encode(row['overview'] or b'').decode(), 'columns': OVERVIEW,
            'version': row['version']}
