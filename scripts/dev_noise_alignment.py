"""Offline-only fallback. Low-rate waveforms are sensitive and must stay in memory."""
import numpy as np
from scipy import signal

RATE = 2000
MIN_RMS = 1e-4
MIN_PEAK = .85
MIN_GAP = .08
RADIUS = RATE // 4


def downsample(pcm):
    if (pcm.ndim != 1 or pcm.dtype.kind != 'f' or len(pcm) < 48000
            or not np.isfinite(pcm).all()):
        raise ValueError('Expected finite 48 kHz mono audio of at least one second')
    return signal.resample_poly(pcm, 1, 48000 // RATE).astype(np.float32)


def match(reference, query):
    """Full overlaps only. Compute the sliding Pearson correlation in float64."""
    if any(x.ndim != 1 or x.dtype.kind != 'f' or not np.isfinite(x).all()
           for x in (reference, query)):
        raise ValueError('Expected two finite waveforms')
    n = len(query)
    if n < RATE or n > len(reference):
        return None
    q = query.astype(np.float64)
    q -= q.mean()
    energy = q @ q
    floor = n * MIN_RMS**2
    if energy < floor:
        return None

    def sums(x):
        cumulative = np.empty(len(x)+1)
        cumulative[0] = 0.
        np.cumsum(x, out=cumulative[1:])
        return cumulative[n:] - cumulative[:-n]

    x = reference.astype(np.float64)
    variance = sums(x*x) - sums(x)**2 / n
    valid = variance >= floor
    scores = signal.correlate(x, q, mode='valid', method='fft')
    scores[~valid] = 0.
    scores /= np.sqrt(np.maximum(variance, floor) * energy)
    peak = int(scores.argmax())
    best = scores[peak]
    if best < MIN_PEAK:
        return None
    scores[max(0, peak-RADIUS):peak+RADIUS+1] = 0.
    if best - scores.max() < MIN_GAP:
        return None
    return round(peak * 1000 / RATE)


def fallback(estimates, ids, references, pcm):
    """Never override accepted or ambiguous spectral results."""
    if len(ids) != 5 or len(set(ids)) != 5 or len(estimates) != 5:
        raise ValueError('Five distinct eligible candidates required')
    if any(pos is not None for pos in estimates):
        return None
    query = downsample(pcm)
    return [match(references[i], query) for i in ids]
