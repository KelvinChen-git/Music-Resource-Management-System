"""Short synthetic signals only. No private audio, checkpoint or network required."""
from io import BytesIO
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'services/audio-search'))
from discovery_audio import decode_query, encode_query, MAX_QUERY_BYTES
from discovery_index import DiscoveryError, SAMPLE_RATE, WINDOW_SAMPLES


def tone(frames, rate=8000, *, fmt='WAV', channels=1):
    raw = BytesIO()
    samples = .1 * np.sin(2*np.pi * 440 * np.arange(frames) / rate)
    sf.write(raw, np.tile(samples[:, None], (1, channels)), rate, format=fmt)
    return raw.getvalue()


class QueryAudioTest(unittest.TestCase):
    def test_wav_stereo_resample_and_inclusive_boundaries(self):
        for frames in (8000, 30*8000):
            pcm = decode_query(tone(frames, channels=2))
            self.assertEqual(pcm.shape, (frames * SAMPLE_RATE // 8000,))
            self.assertTrue(np.isfinite(pcm).all())

    def test_mp3_length_from_actual_decoder(self):
        self.assertEqual(len(decode_query(tone(44100*2, 44100, fmt='MP3'))), SAMPLE_RATE * 2)

    def test_mp3_matches_one_pass_after_multiple_block_boundaries(self):
        raw = tone(SAMPLE_RATE * 5, SAMPLE_RATE, fmt='MP3')
        expected, rate = sf.read(BytesIO(raw), dtype='float32')
        self.assertEqual(rate, SAMPLE_RATE)
        np.testing.assert_array_equal(decode_query(raw), expected)

    def test_duration_by_one_frame(self):
        for frames in (7999, 30*8000+1):
            with self.assertRaises(DiscoveryError) as exc:
                decode_query(tone(frames))
            self.assertEqual(exc.exception.kind, 'invalid_duration')

    def test_refuse_invalid_bytes_silent_and_wrong_format(self):
        silent = BytesIO()
        sf.write(silent, np.zeros(8000), 8000, format='WAV')
        for raw in (b'', b'not audio', tone(8000, fmt='FLAC'), tone(8000, channels=3),
                    silent.getvalue(), bytes(MAX_QUERY_BYTES+1)):
            with self.assertRaises(DiscoveryError):
                decode_query(raw)

    def test_tail_padding_and_unit_mean(self):
        def fake(blocks):
            self.assertEqual(blocks.shape, (2, WINDOW_SAMPLES))
            self.assertTrue(blocks[1, :7*SAMPLE_RATE].any())
            self.assertFalse(blocks[1, 7*SAMPLE_RATE:].any())
            return np.eye(2, 512, dtype=np.float32)
        encoder = Mock()
        encoder.encode_audio.side_effect = fake
        vector = encode_query(tone(12*8000), encoder)
        np.testing.assert_allclose(vector[:2], [2**-.5]*2)
        self.assertAlmostEqual(np.linalg.norm(vector), 1.)

    def test_longest_upload_uses_two_batches(self):
        encoder = Mock()
        encoder.encode_audio.side_effect = lambda x: np.eye(len(x), 512, dtype=np.float32)
        encode_query(tone(30*8000), encoder)
        self.assertEqual([len(call.args[0]) for call in encoder.encode_audio.call_args_list], [4, 1])
