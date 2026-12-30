"""Bounded, in-memory decoding of private audio queries. No filename or remote URL."""
from io import BytesIO

import numpy as np

from discovery_index import DiscoveryError, SAMPLE_RATE, WINDOW_SAMPLES, matrix, require, window_bounds

MAX_QUERY_BYTES = 10 * 1024 * 1024


def decode_query(raw):
    import soundfile as sf

    require(0 < len(raw) <= MAX_QUERY_BYTES, 'Invalid query size', 413, 'request_too_large')
    try:
        with sf.SoundFile(BytesIO(raw)) as stream:
            require(stream.format in ('MP3', 'WAV', 'WAVEX') and
                    (stream.format != 'MP3' or stream.subtype == 'MPEG_LAYER_III'),
                    'MP3 or WAV required', 415, 'unsupported_audio')
            rate = stream.samplerate
            require(8000 <= rate <= 192000 and stream.channels in (1, 2),
                    'Unsupported audio properties', 415, 'unsupported_audio')
            # Read to actual EOF, including the first excess sample. MP3 header estimates vary.
            chunks, frames = [], 0
            buffer = np.empty((65536, stream.channels), dtype=np.float32)
            while True:
                block = stream.read(out=buffer[:min(65536, 30 * rate + 1 - frames)])
                if not len(block):
                    break
                frames += len(block)
                require(frames <= 30 * rate, 'Maximum duration is 30 seconds', 400, 'invalid_duration')
                require(np.isfinite(block).all(), 'Invalid samples', 400, 'invalid_audio')
                chunks.append(block.mean(axis=1))
            require(frames >= rate, 'Minimum duration is one second', 400, 'invalid_duration')
    except DiscoveryError:
        raise
    except (RuntimeError, ValueError, OSError):
        raise DiscoveryError(415, 'unsupported_audio', 'Unreadable audio') from None

    samples = np.concatenate(chunks)
    require(np.isfinite(samples).all() and np.any(samples), 'Empty audio signal', 400, 'invalid_audio')
    if rate != SAMPLE_RATE:
        import librosa
        size = (frames * SAMPLE_RATE + rate - 1) // rate
        samples = librosa.resample(samples, orig_sr=rate, target_sr=SAMPLE_RATE, res_type='soxr_hq', fix=False)
        samples = librosa.util.fix_length(samples, size=size)
    require(np.isfinite(samples).all(), 'Invalid audio signal', 400, 'invalid_audio')
    return samples


def encode_query(raw, encoder):
    samples = decode_query(raw)
    bounds = window_bounds(len(samples))
    vectors = []
    for offset in range(0, len(bounds), 4):
        batch = bounds[offset:offset+4]
        waveforms = np.zeros((len(batch), WINDOW_SAMPLES), dtype=np.float32)
        for i, (start, end) in enumerate(batch):
            waveforms[i, :end-start] = samples[start:end]
        vectors.append(matrix(encoder.encode_audio(waveforms), (len(batch), 512)).astype(np.float32))
    mean = np.concatenate(vectors).mean(axis=0, dtype=np.float64)
    norm = np.linalg.norm(mean)
    require(norm > 1e-12, 'Invalid audio embedding', 503, 'worker_unavailable')
    return (mean / norm).tolist()
