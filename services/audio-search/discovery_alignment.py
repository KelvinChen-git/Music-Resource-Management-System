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
    return _signature(samples)


def _signature(samples):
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
    return _peak(_scores(reference, query), HOP_MS)


def _scores(reference, query):
    for x in (reference, query):
        require(x.ndim == 2 and x.shape[1] == BANDS and x.dtype == np.int8 and len(x) > 0,
                'Expected nonempty spectral signature')
    if len(reference) < len(query):
        return np.empty(0, dtype=np.float32)
    # Use float accumulators: an int8 dot product wraps around.
    scores = np.zeros(len(reference) - len(query) + 1, dtype=np.float32)
    for a, b in zip(reference.T, query.T):
        scores += np.correlate(a.astype(np.float32), b.astype(np.float32), mode='valid')
    scores /= len(query) * 127.**2
    return scores


def _peak(scores, step_ms):
    if not len(scores):
        return Estimate(None, 0., 0.)
    best = int(scores.argmax())
    peak = float(scores[best])
    radius = EXCLUSION_MS // step_ms
    scores[max(0, best-radius):best+radius+1] = 0
    margin = peak - float(scores.max())
    accepted = peak >= MIN_SCORE and margin >= MIN_MARGIN
    return Estimate(best * step_ms if accepted else None, peak, margin)


@dataclass(frozen=True)
class DualQuery:
    samples: int
    primary: np.ndarray
    shifted: np.ndarray


def dual_query(pcm):
    """Share this pair across allowed candidates; no extra reference storage."""
    return DualQuery(len(pcm), signature(pcm), _signature(pcm[HOP//2:]))


def locate_dual(reference, reference_samples, query):
    """Joint confidence gate across the 0 and 5 ms phases, with exact EOF bounds."""
    require(type(reference_samples) is int and reference_samples >= SAMPLE_RATE
            and len(reference) == (reference_samples - FRAME) // HOP - 3,
            'Reference length does not match signature')
    last = (reference_samples - query.samples) // (HOP // 2)
    if last < 0:
        return Estimate(None, 0., 0.)
    scores = np.empty(last + 1, dtype=np.float32)
    scores[::2] = _scores(reference, query.primary)[:last//2 + 1]
    # Query begins 5 ms later: correlation bin k means original start 10*k - 5 ms.
    # Skip the negative offset and never round a partial overlap past EOF.
    if last:
        scores[1::2] = _scores(reference, query.shifted)[1:1 + (last+1)//2]
    return _peak(scores, HOP_MS // 2)
