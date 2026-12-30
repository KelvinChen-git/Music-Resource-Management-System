"""Offline, single-candidate time refinement. Never changes track rank or membership."""
from dataclasses import dataclass

import numpy as np

from discovery_index import SAMPLE_RATE, require

HOP_MS = 10
HOP = SAMPLE_RATE * HOP_MS // 1000
FRAME = 4 * HOP
BANDS = 24
MIN_SCORE = .78
MIN_MARGIN = .08
EXCLUSION_MS = 250
# Integer FFT bins, approximately logarithmic from 100 Hz to 7.5 kHz.
EDGES = np.rint(np.geomspace(4, 300, BANDS + 1)).astype(int)
WINDOW = np.hanning(FRAME).astype(np.float32)


def signature(samples):
    """48 kHz mono -> compact signed spectral changes; temporary FFTs are bounded."""
    require(samples.ndim == 1 and len(samples) >= SAMPLE_RATE
            and np.issubdtype(samples.dtype, np.floating) and np.isfinite(samples).all(),
            'Expected finite mono audio of at least one second')
    frames = np.lib.stride_tricks.sliding_window_view(samples, FRAME)[::HOP]
    levels = np.empty((len(frames), BANDS), dtype=np.float32)
    for i in range(0, len(frames), 256):
        spectrum = np.abs(np.fft.rfft(frames[i:i+256] * WINDOW))
        grouped = np.add.reduceat(spectrum[:, :EDGES[-1]], EDGES[:-1], axis=1)
        levels[i:i+256] = np.log1p(grouped)
    # Compare spectra 40 ms apart. Flat or silent frames must not vote for a match.
    delta = levels[4:] - levels[:-4]
    strength = np.linalg.norm(delta, axis=1, keepdims=True)
    unit = delta / np.maximum(strength, .1)
    return np.rint(unit * 127).astype(np.int8)


@dataclass(frozen=True)
class Estimate:
    start_ms: int | None
    score: float
    margin: float


def locate(reference, query):
    """Scan only complete overlaps. Abstain on low evidence or competing offsets."""
    for x in (reference, query):
        require(x.ndim == 2 and x.shape[1] == BANDS and x.dtype == np.int8 and len(x) > 0,
                'Expected nonempty spectral signature')
    if len(reference) < len(query):
        return Estimate(None, 0., 0.)
    # Use float accumulators: an int8 dot product wraps around.
    scores = np.zeros(len(reference) - len(query) + 1, dtype=np.float32)
    for a, b in zip(reference.T, query.T):
        scores += np.correlate(a.astype(np.float32), b.astype(np.float32), mode='valid')
    scores /= len(query) * 127.**2
    best = int(scores.argmax())
    peak = float(scores[best])
    radius = EXCLUSION_MS // HOP_MS
    scores[max(0, best-radius):best+radius+1] = 0
    margin = peak - float(scores.max())
    accepted = peak >= MIN_SCORE and margin >= MIN_MARGIN
    return Estimate(best * HOP_MS if accepted else None, peak, margin)
