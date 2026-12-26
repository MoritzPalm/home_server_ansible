"""Flag lossless files that were transcoded from a lossy source (MP3/AAC/Opus saved as FLAC).

Lossy encoders low-pass the audio: ~16 kHz at 128 kbps, ~19-20 kHz at 320 kbps. A real lossless
file rolls off gradually up to ~22 kHz; a transcode keeps the encoder's cliff. This finds the cliff.

Usage: python3 fakeflac.py [-v] FILE...   exit 1 if any file looks transcoded (badfiles uses this).
A flag means "look at the spectrogram", not "certainly fake": some masters are low-passed too.
"""
import subprocess
import sys

import numpy as np

FRAME = 4096
BAND = 250  # Hz per smoothing band
CLIFF_DB = 25  # drop across 1 kHz that counts as an encoder cut-off
DEPTH_DB = 40  # the cliff ends this far below the 2-8 kHz level
FLAT_DB = 12  # above the cliff only a flat noise floor is left
MAX_CUTOFF = 20600  # LAME stops at ~20.5 kHz; CD masters are filtered at ~21-22 kHz, so higher cliffs are genuine


def samples(path, seconds=60):
    probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries",
                            "stream=sample_rate:format=duration", "-of", "default=nw=1:nk=1", path],
                           capture_output=True, text=True, check=True).stdout.split()
    rate, duration = int(probe[0]), float(probe[1])
    start = max(0.0, duration / 2 - seconds / 2)
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(start), "-t", str(seconds), "-i", path,
                          "-ac", "1", "-f", "f32le", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.float32), rate


def spectrum(x, rate):
    """Mean power per BAND Hz, in dB, and the band start frequencies."""
    n = len(x) // FRAME
    if n < 8:
        raise ValueError("too short")
    frames = x[: n * FRAME].reshape(n, FRAME) * np.hanning(FRAME)
    power = (np.abs(np.fft.rfft(frames, axis=1)) ** 2).mean(axis=0)
    freqs = np.fft.rfftfreq(FRAME, 1 / rate)
    edges = np.arange(0, rate / 2, BAND)
    bands = np.array([power[(freqs >= e) & (freqs < e + BAND)].mean() for e in edges])
    return 10 * np.log10(bands + 1e-20), edges


def cutoff(db, edges):
    """Frequency of an encoder-style cliff above 15 kHz, or None."""
    ref = np.median(db[(edges >= 2000) & (edges < 8000)])
    step = int(1000 / BAND)
    for i in range(len(edges) - step):
        if edges[i] < 15000 or edges[i] > MAX_CUTOFF:
            continue
        # below 18 kHz no master is filtered, so a softer 1 kHz transition counts too (quiet tracks)
        for gap in ((0, step) if edges[i] < 18000 else (0,)):
            before, after, rest = db[i - step:i].mean(), db[i + gap:i + gap + step].mean(), db[i + gap + step:]
            flat = len(rest) == 0 or rest.max() - rest.min() < FLAT_DB
            if before - after > CLIFF_DB and after < ref - DEPTH_DB and flat:
                return edges[i] + gap * BAND // 2
    return None


def verdict(f):
    if f is None:
        return "ok"
    if f < 17000:
        return f"TRANSCODED? cut-off {f / 1000:.1f} kHz (like MP3 <= 128 kbps)"
    if f < 19000:
        return f"TRANSCODED? cut-off {f / 1000:.1f} kHz (like MP3 160-192 kbps)"
    return f"TRANSCODED? cut-off {f / 1000:.1f} kHz (like MP3/AAC 256-320 kbps)"


def check(path):
    x, rate = samples(path)
    db, edges = spectrum(x, rate)
    return verdict(cutoff(db, edges))


def selftest():
    rate = 44100
    rng = np.random.default_rng(0)
    noise = rng.standard_normal(rate * 10).astype(np.float32)
    full = np.fft.irfft(np.fft.rfft(noise) / np.sqrt(1 + np.fft.rfftfreq(len(noise), 1 / rate) / 2000))
    spec = np.fft.rfft(full)
    spec[np.fft.rfftfreq(len(full), 1 / rate) > 16000] *= 1e-5
    cut = np.fft.irfft(spec)
    assert cutoff(*spectrum(full.astype(np.float32), rate)) is None
    f = cutoff(*spectrum(cut.astype(np.float32), rate))
    assert f is not None and 15500 <= f <= 16500, f


if __name__ == "__main__":
    selftest()
    verbose = "-v" in sys.argv
    bad = 0
    for p in [a for a in sys.argv[1:] if a != "-v"]:
        try:
            v = check(p)
        except (subprocess.CalledProcessError, ValueError, IndexError) as e:
            v = f"could not analyse ({e.__class__.__name__})"
        if v != "ok":
            bad += v.startswith("TRANSCODED")
        if verbose or v != "ok":
            print(f"{p}: {v}")
    sys.exit(1 if bad else 0)
