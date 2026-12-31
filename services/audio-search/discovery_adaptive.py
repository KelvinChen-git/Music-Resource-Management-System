"""Offline top-candidate localization. Only the position (not a pruned margin) is public."""
from dataclasses import dataclass

import numpy as np
from scipy.fft import irfft, next_fast_len, rfft

from discovery_alignment import (BANDS, FRAME, HOP, HOP_MS, MIN_MARGIN, MIN_SCORE,
                                 _peak, _scores, locate_dual)
from discovery_index import SAMPLE_RATE, require


@dataclass(frozen=True)
class Scan:
    start_ms: int | None
    possible: int
    evaluated: int
    mode: str


def _primary(reference, query):
    # Circular correlation is linear for every complete overlap. For <=10 s,
    # per-band integer dot products fit exactly in float32. Reconstruct those
    # integers and accumulate in the original order before dividing as in 080.
    width = next_fast_len(len(reference), real=True)
    acc = np.zeros(len(reference)-len(query)+1, dtype=np.float32)
    for i in range(0, BANDS, 4):
        a = rfft(reference[:, i:i+4].T.astype(np.float64), width)
        b = rfft(query[:, i:i+4].T.astype(np.float64), width)
        block = irfft(a * b.conj(), width)[:, :len(acc)]
        for row in block:
            acc += np.rint(row).astype(np.float32)
    acc /= len(query) * 127.**2
    return acc


def _possible(primary_scores, query, count):
    # At shifted index j (>=1), average the two adjacent primary dot products.
    # On the common reference frames this is equivalent to averaging adjacent
    # query rows. Bound the residual dot product and up to two boundary rows.
    p = query.primary.astype(np.float64)
    n = len(query.shifted)
    mean = p[:n].copy()
    mean[:len(p)-1] += p[1:]
    residual = query.shifted - mean / 2
    # Every quantized reference row has norm <=127 + sqrt(24)/2 < 130.
    slack = (130 * np.linalg.norm(residual, axis=1).sum() + 130**2) / (n * 127**2)
    upper = np.full(count, np.inf)
    m = min(count, len(primary_scores)-1)
    upper[:m] = (primary_scores[:m] + primary_scores[1:m+1]) * (len(p)/(2*n)) + slack
    # Below this cutoff a position cannot be accepted or veto any accepted
    # peak. Allow 0.001 for float32 accumulation/normalization roundoff.
    cutoff = MIN_SCORE - MIN_MARGIN - .001
    return np.flatnonzero(upper >= cutoff) + 1


def locate_adaptive(reference, reference_samples, query):
    """Use with signatures from discovery_alignment; reuse one primary scan."""
    require(type(reference_samples) is int and reference_samples >= SAMPLE_RATE
            and reference.shape == ((reference_samples - FRAME) // HOP - 3, BANDS)
            and reference.dtype == np.int8, 'Invalid reference')
    last = (reference_samples - query.samples) // (HOP // 2)
    count = max(0, (last+1)//2)
    if last < 0:
        return Scan(None, 0, 0, 'short')
    if query.samples > 10*SAMPLE_RATE:
        return Scan(locate_dual(reference, reference_samples, query).start_ms, count, count, 'long')
    for x in (reference, query.primary, query.shifted):
        require(x.dtype == np.int8 and x.shape[1] == BANDS and
                np.einsum('ij,ij->i', x, x, dtype=np.int32).max() <= 130**2,
                'Signature outside norm bound')
    primary = _primary(reference, query.primary)
    bins = _possible(primary, query, count)
    scores = np.zeros(last+1, dtype=np.float32)
    scores[::2] = primary[:last//2+1]
    if len(bins) > 64:
        scores[1::2] = _scores(reference, query.shifted)[1:count+1]
        mode, evaluated = 'full', count
    else:
        n = len(query.shifted)
        for j in bins:
            scores[2*j-1] = _scores(reference[j:j+n], query.shifted)[0]
        mode, evaluated = ('sparse' if len(bins) else 'skip'), len(bins)
    return Scan(_peak(scores, HOP_MS//2).start_ms, count, evaluated, mode)
