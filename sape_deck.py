"""SAPE's player engine: a track is decoded once to 16-bit PCM and played from there.

QMediaPlayer cannot loop part of a track without a gap and reacts with a delay. Here a loop is
rendered into the stream, so it is exact to the sample and gapless; CUE starts at once; and the
deep zoom of the waveform reads the real samples.

Pieces: Pcm (FFmpeg decodes into a memory-mapped temp file, readable while it grows),
DeckCore (play position, loop and the rendered stream, no Qt, tested directly), _Output (the
audio device in its own thread, so a busy window never starves it) and Deck (what the window uses).
"""
import math, os, subprocess, tempfile, threading, time
from collections import deque

import numpy as np
from PySide6.QtCore import QCoreApplication, QMetaObject, QObject, Qt, QThread, QTimer, Signal, Slot

SR = 44100
BUFFER = 0.25           # seconds queued in the audio device: covers hiccups of the UI thread
FEED_MS = 10
BUFFER_BYTES = int(SR * BUFFER) * 4


class Pcm:
    """A track decoded by FFmpeg (stereo, 44.1 kHz, int16) into a temporary file that is memory
    mapped, so a two-hour mix does not fill the RAM. Frames [0, frames) are ready."""

    def __init__(self, path, duration=None):
        # duration is the library's estimate (VBR MP3 can be off a little): room for 2 % + 10 s more
        self.capacity = int(((duration or 900) * 1.02 + 10) * SR)
        self.file = tempfile.TemporaryFile(prefix='sape-pcm-')
        self.file.truncate(self.capacity * 4)
        self.data = np.memmap(self.file, np.int16, 'r+', shape=(self.capacity, 2))
        self.frames, self.peak, self.done, self.error = 0, 1, False, ''
        self.cancelled, self.proc = False, None
        self.thread = threading.Thread(target=self._run, args=(str(path),), name='SAPE decode', daemon=True)
        self.thread.start()

    def _run(self, path):
        cmd = ['ffmpeg', '-nostdin', '-v', 'error', '-i', path, '-map', '0:a:0', '-vn',
               '-ac', '2', '-ar', str(SR), '-f', 's16le', '-']
        err = tempfile.TemporaryFile()
        try:
            self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=err)
        except OSError as e:
            self.error, self.done = f'FFmpeg nicht startbar: {e}', True
            err.close(); return
        rest = b''
        try:
            while not self.cancelled and self.frames < self.capacity:
                chunk = self.proc.stdout.read(1 << 17)
                if not chunk: break
                chunk = rest + chunk
                n = min(len(chunk) // 4, self.capacity - self.frames)
                rest = chunk[n * 4:]
                if n:
                    a = np.frombuffer(chunk, np.int16, n * 2).reshape(n, 2)
                    self.data[self.frames:self.frames + n] = a
                    self.peak = max(self.peak, int(np.abs(a.astype(np.int32)).max()))
                    self.frames += n     # only after the data is there: readers check frames
        finally:
            if self.proc.poll() is None and (self.cancelled or self.frames >= self.capacity): self.proc.kill()
            self.proc.stdout.close(); code = self.proc.wait()
            if code and not self.cancelled and not self.frames:
                err.seek(0); self.error = 'FFmpeg: ' + err.read().decode('utf-8', 'replace').strip()[-300:]
            elif not self.frames and not self.cancelled:
                self.error = 'Keine Audiodaten.'
            err.close()
            self.done = True
            if self.cancelled: self.data = None; self.file.close()

    @property
    def seconds(self): return self.frames / SR

    def close(self):
        """Stop decoding; the file goes away once nothing reads it any more."""
        self.cancelled = True
        if self.proc and self.proc.poll() is None:
            try: self.proc.kill()
            except OSError: pass
        if self.done: self.data = None; self.file.close()


class DeckCore:
    """Play position, loop and the stream sent to the device, in frames.

    render(n) fills the next n frames of the stream: from the track, wrapping at the loop end while
    the loop is on, silence when paused or when the decoder is behind. segments maps stream frames
    (counted since the output last started) back to track frames, so the playhead shows what is
    actually heard, not what was queued."""

    def __init__(self):
        self.lock = threading.RLock()
        self.pcm = None
        self.pos = 0              # next track frame to render
        self.loop = None          # (start, end) in frames
        self.loop_on = False
        self.rendering = False
        self.stream = 0           # frames rendered since restart()
        self.start = 0            # track frame the stream started at
        self.epoch = 0            # counts restarts: stream frames of different epochs don't mix
        self.segments = deque()   # [stream_start, track_start, length]
        self.at_end = False

    def restart(self, pos):
        with self.lock:
            self.pos = self.start = max(0, int(pos)); self.stream = 0; self.epoch += 1
            self.segments.clear(); self.at_end = False

    def render(self, n):
        """Up to n frames: fewer when the decoder is behind or the track has ended (the device then
        waits instead of queueing silence that would delay the music)."""
        out = np.zeros((n, 2), np.int16)
        i = 0
        with self.lock:
            pcm = self.pcm
            if self.rendering and pcm is not None and pcm.data is not None:
                while i < n:
                    ready = pcm.frames
                    lo, hi = self.loop if self.loop_on and self.loop else (None, None)
                    if hi is not None and self.pos >= hi and lo < min(hi, ready):
                        self.pos = lo                    # loop end: straight back to the loop start
                    limit = min(ready, hi) if hi is not None else ready
                    take = min(n - i, limit - self.pos)
                    if take > 0:
                        out[i:i + take] = pcm.data[self.pos:self.pos + take]
                        self._segment(self.stream + i, self.pos, take)
                        self.pos += take; i += take
                        continue
                    if pcm.done and self.pos >= ready:
                        if hi is not None and lo < ready: self.pos = lo; continue   # loop past the track end
                        self.at_end = True
                    break                                # track end, or the decoder is behind
            self.stream += i
        return out[:i]

    def _segment(self, s, t, n):
        last = self.segments[-1] if self.segments else None
        if last and last[0] + last[2] == s and last[1] + last[2] == t: last[2] += n
        else: self.segments.append([s, t, n])

    def track_frame(self, played):
        """Track frame heard after `played` stream frames (read only)."""
        with self.lock:
            found = None
            for sg in self.segments:
                if sg[0] > played: break
                found = sg
            if found is None: return self.segments[0][1] if self.segments else self.start
            s, t, n = found
            return t + min(played - s, n)

    def prune(self, played):
        with self.lock:
            segs = self.segments
            while len(segs) > 1 and segs[1][0] <= played: segs.popleft()

    def finished(self, played):
        """The end of the track has been rendered and heard."""
        with self.lock:
            if not self.at_end: return False
            last = self.segments[-1] if self.segments else None
            return not last or played >= last[0] + last[2]

    def future_ok(self, played, loop, on):
        """Whether what is queued but not yet heard is still right with this loop: one straight run
        that does not pass the loop end. Otherwise the output must restart at the heard position."""
        with self.lock:
            ahead = [sg for sg in self.segments if sg[0] + sg[2] > played]
            if len(ahead) > 1: return False
            if not on or not loop: return True
            return self.pos <= loop[1]


class _NullSink:
    """Stands in for the audio device in tests and without an output: plays in real time and
    stalls like a device when it runs out of data."""
    def __init__(self, size): self.size = size; self.reset()
    def start(self):
        self.t0 = self.last = time.perf_counter(); self.written = self.played = 0; self.credit = 0.0
        return self
    def _advance(self):
        if self.t0 is None: return
        now = time.perf_counter(); self.credit += (now - self.last) * SR; self.last = now
        take = min(int(self.credit), (self.written - self.played) // 4)
        self.played += take * 4; self.credit -= take
        if self.written == self.played: self.credit = 0.0      # time without data is lost
    def write(self, data): self._advance(); self.written += len(data); return len(data)
    def bytesFree(self): self._advance(); return max(0, self.size - (self.written - self.played)) if self.t0 else 0
    def processedUSecs(self): self._advance(); return int(self.played / 4 / SR * 1e6)
    def reset(self): self.t0 = None; self.written = self.played = 0; self.credit = 0.0
    def stop(self): self.reset()
    def setVolume(self, v): pass
    def deleteLater(self): pass


class _Output(QObject):
    """Owns the QAudioSink in its own thread. Commands come in a queue (process() runs them),
    feed() tops up the device every 10 ms and reports the heard position."""
    ended = Signal(int)
    failed = Signal(str)

    def __init__(self, core):
        super().__init__()
        self.core = core
        self.commands = deque()
        self.sink = self.io = self.timer = None
        self.device_id = None
        self.running = False
        self.gen = 0
        self.pending = b''
        self.volume, self.applied_volume = 1.0, None
        self.clock = None          # callback(played, time, gen, epoch), set by Deck

    def _sink(self):
        if os.environ.get('SAPE_AUDIO') == 'none':
            return self.sink or _NullSink(BUFFER_BYTES)
        from PySide6.QtMultimedia import QAudioFormat, QAudioSink, QMediaDevices
        dev = QMediaDevices.defaultAudioOutput()
        if self.sink is not None and not isinstance(self.sink, _NullSink) and dev.id() == self.device_id:
            return self.sink
        if self.sink is not None: self.sink.stop(); self.sink.deleteLater()
        fmt = QAudioFormat(); fmt.setSampleRate(SR); fmt.setChannelCount(2); fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
        if dev.isNull() or not dev.isFormatSupported(fmt):
            self.failed.emit('Kein passender Audioausgang gefunden.'); self.device_id = None
            return _NullSink(BUFFER_BYTES)
        sink = QAudioSink(dev, fmt, self); sink.setBufferSize(BUFFER_BYTES)
        self.device_id, self.applied_volume = dev.id(), None
        return sink

    @Slot()
    def process(self):
        if self.timer is None:
            self.timer = QTimer(self); self.timer.setTimerType(Qt.TimerType.PreciseTimer)
            self.timer.setInterval(FEED_MS); self.timer.timeout.connect(self.feed)
        while self.commands:
            cmd = self.commands.popleft()
            if cmd[0] == 'play':
                if any(c[0] in ('play', 'halt') for c in self.commands): continue   # superseded
                self.gen = cmd[2]; self.core.restart(cmd[1]); self._start()
            elif cmd[0] == 'halt':
                self.running = False; self.timer.stop()
                if self.sink is not None: self.sink.reset()
            elif cmd[0] == 'loop':
                _, loop, on = cmd
                if self.running:
                    played = self._played()
                    heard = self.core.track_frame(played)
                    ok = self.core.future_ok(played, loop, on)
                    with self.core.lock: self.core.loop, self.core.loop_on = loop, on
                    if not ok: self.core.restart(heard); self._start()
                else:
                    with self.core.lock: self.core.loop, self.core.loop_on = loop, on
            elif cmd[0] == 'quit':
                self.running = False
                if self.timer: self.timer.stop()
                if self.sink is not None: self.sink.stop()
                # hand the stopped objects back to the main thread, which destroys them
                self.moveToThread(QCoreApplication.instance().thread())
                return

    def _start(self):
        self.sink = self._sink()
        self.sink.reset(); self.io = self.sink.start(); self.pending = b''
        self.running = True; self.feed(); self.timer.start()

    def _played(self):
        return self.sink.processedUSecs() * SR // 1_000_000 if self.sink is not None else 0

    def feed(self):
        if not self.running: return
        if self.applied_volume != self.volume:
            self.sink.setVolume(self.volume); self.applied_volume = self.volume
        if self.pending:
            n = self.io.write(self.pending); self.pending = self.pending[max(0, n):]
        free = self.sink.bytesFree() // 4
        if not self.pending and free >= 256:
            data = self.core.render(free).tobytes()
            if data: n = self.io.write(data); self.pending = data[max(0, n):]
        played = self._played()
        self.core.prune(played)
        if self.clock and played: self.clock(played, time.perf_counter(), self.gen, self.core.epoch)
        if self.core.finished(played):
            self.running = False; self.timer.stop(); self.sink.reset(); self.ended.emit(self.gen)


class Deck(QObject):
    """The player the window uses: load, play/pause, seek, loop, volume; positions in seconds."""
    stateChanged = Signal(bool)     # playing
    error = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.core = DeckCore()
        self.pcm = None
        self.hint = 0.0
        self.playing = False
        self.paused = 0               # track frame while paused
        self.gen = 0                  # counts play/seek/pause: reports of older ones are ignored
        self.reports = deque(maxlen=48)   # (played, time) from the audio thread, about the last 0.5 s
        self.epoch = None
        self.last = 0
        self.loop, self.loop_on = None, False
        self.audio_thread = QThread(); self.audio_thread.setObjectName('SAPE audio')
        self.out = _Output(self.core); self.out.moveToThread(self.audio_thread)
        self.out.clock = self._heard
        self.out.ended.connect(self._ended); self.out.failed.connect(self.error)
        self.audio_thread.start()
        self.checker = QTimer(self); self.checker.setInterval(200); self.checker.timeout.connect(self._check_decode)

    # ----- talking to the audio thread -----
    def _send(self, *cmd):
        self.out.commands.append(cmd)
        QMetaObject.invokeMethod(self.out, 'process', Qt.ConnectionType.QueuedConnection)

    def _heard(self, played, t, gen, epoch):       # runs in the audio thread
        if gen != self.gen: return
        if epoch != self.epoch: self.reports = deque(maxlen=48); self.epoch = epoch
        self.reports.append((played, t))

    def _restart(self, frame):
        self.gen += 1; self.reports = deque(maxlen=48); self.epoch = None; self.last = frame

    @Slot(int)
    def _ended(self, gen):
        if gen != self.gen or not self.playing: return
        self.playing = False; self.core.rendering = False
        self.paused = self.pcm.frames if self.pcm else 0; self.gen += 1
        self.stateChanged.emit(False)

    def _check_decode(self):
        pcm = self.pcm
        if pcm is None or not pcm.done: return
        self.checker.stop()
        if pcm.error: self.pause(); self.error.emit(pcm.error)

    # ----- the deck -----
    def load(self, path, duration=None, start=0.0):
        self.pause()
        old = self.pcm
        self.pcm = Pcm(path, duration); self.hint = float(duration or 0)
        with self.core.lock:
            self.core.pcm = self.pcm; self.core.loop, self.core.loop_on = None, False
        self.loop, self.loop_on = None, False
        if old: old.close()
        self.paused = self._frame(start)
        self.checker.start()

    def unload(self):
        self.pause()
        with self.core.lock: self.core.pcm = None
        if self.pcm: self.pcm.close()
        self.pcm, self.paused, self.hint = None, 0, 0.0

    def is_playing(self): return self.playing

    def play(self):
        if self.playing or self.pcm is None: return
        if self.pcm.done and self.paused >= self.pcm.frames: return     # at the end, like a deck
        self._restart(self.paused); self.playing = True; self.core.rendering = True
        self._send('play', self.paused, self.gen)
        self.stateChanged.emit(True)

    def pause(self):
        if not self.playing: return
        self.paused = self._now(); self.gen += 1
        self.playing = False; self.core.rendering = False
        self._send('halt')
        self.stateChanged.emit(False)

    def seek(self, sec):
        f = self._frame(sec)
        if self.loop_on and self.loop and not self.loop[0] <= f < self.loop[1]:
            self._set_loop(self.loop, False)                # jumping out of the loop ends it
        if self.playing:
            self._restart(f); self._send('play', f, self.gen)
        else: self.paused = f

    def set_loop(self, start=None, end=None, on=True):
        """Loop from start to end (seconds); on=False keeps it but plays through. No start: no loop."""
        if start is None: return self._set_loop(None, False)
        lo = self._frame(start); hi = max(lo + 1, int(round(float(end) * SR)))
        self._set_loop((lo, hi), on)

    def _set_loop(self, loop, on):
        self.loop, self.loop_on = loop, bool(on and loop)
        self._send('loop', self.loop, self.loop_on)

    def loop_active(self): return self.loop_on

    def set_volume(self, v): self.out.volume = max(0.0, min(1.0, float(v)))

    def position(self):
        return self._now() / SR

    def duration(self):
        if self.pcm and self.pcm.done and self.pcm.frames: return self.pcm.frames / SR
        return self.hint

    def _frame(self, sec):
        f = max(0, int(round(float(sec) * SR)))
        total = self.pcm.frames if self.pcm and self.pcm.done else None
        return min(f, total) if total is not None else f

    def _now(self):
        """Heard position. Each report from the device is a lower bound (it counts in blocks), so the
        best estimate is the highest report carried forward to now: smooth, and within a block."""
        if not self.playing: return self.paused
        reports, epoch = self.reports, self.epoch
        if not reports or epoch != self.core.epoch: return self.last
        now = time.perf_counter()
        newest = reports[-1][0]
        est = max(p + (now - t) * SR for p, t in reports)
        est = min(est, newest + 0.1 * SR)
        f = self.core.track_frame(int(est))
        if self.pcm and self.pcm.done: f = min(f, self.pcm.frames)
        self.last = f
        return f

    def minmax(self, t0, t1, width):
        """Real samples for the deep zoom: per pixel (min, max) of the mono signal, scaled so the
        loudest peak of the track is 1. NaN where nothing is decoded (yet)."""
        pcm = self.pcm
        data = pcm.data if pcm is not None else None
        if data is None or width <= 0 or t1 <= t0: return None
        ready = pcm.frames
        edges = np.floor(np.linspace(t0 * SR, t1 * SR, width + 1)).astype(np.int64)
        lo = np.clip(edges[:-1], 0, ready); hi = np.clip(np.maximum(edges[1:], edges[:-1] + 1), 0, ready)
        valid = hi > lo
        if not valid.any(): return None
        a, b = int(lo[valid][0]), int(hi[valid][-1])
        x = data[a:b].astype(np.int32)
        mono = (x[:, 0] + x[:, 1]).astype(np.float32) / (2 * max(pcm.peak, 1))
        idx = lo[valid] - a
        mins = np.full(width, np.nan, np.float32); maxs = np.full(width, np.nan, np.float32)
        mins[valid] = np.minimum.reduceat(mono, idx); maxs[valid] = np.maximum.reduceat(mono, idx)
        # join neighbouring pixels: each column also reaches the first sample of the next one
        vi = np.flatnonzero(valid); first = mono[idx]
        mins[vi[:-1]] = np.minimum(mins[vi[:-1]], first[1:]); maxs[vi[:-1]] = np.maximum(maxs[vi[:-1]], first[1:])
        return mins, maxs

    def shutdown(self):
        self.pause(); self._send('quit')
        self.audio_thread.quit(); self.audio_thread.wait(2000)
        if self.pcm: self.pcm.close()
