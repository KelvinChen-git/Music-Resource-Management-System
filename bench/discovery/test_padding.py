import copy
import unittest
import numpy as np
from padding_probe import compare_results, compare_vectors, LIMIT
from discovery_index import DiscoveryError


class PaddingProof(unittest.TestCase):
    def test_tolerance_does_not_apply_to_rank_or_clip_identity(self):
        rows = [dict(track_id=str(i), score=0.5, segments=[
            dict(segment_id=str(j), start_ms=j*10000, end_ms=(j+1)*10000, score=0.4)
            for j in range(2)]) for i in range(2)]
        alt = copy.deepcopy(rows)
        alt[0]['segments'][0]['score'] += LIMIT/2
        self.assertLess(compare_results(rows, alt), LIMIT)
        for change in ('rank', 'clip', 'time', 'score', 'nan'):
            alt = copy.deepcopy(rows)
            if change == 'rank':
                alt.reverse()
            elif change == 'clip':
                alt[0]['segments'].reverse()
            elif change == 'time':
                alt[1]['segments'][1]['end_ms'] -= 1
            elif change == 'score':
                alt[0]['score'] += LIMIT*2
            else:
                alt[0]['score'] = float('nan')
            with self.assertRaises(DiscoveryError):
                compare_results(rows,alt)

    def test_rejects_component_drift_even_for_close_cosine(self):
        a = np.zeros(512)
        a[0] = 1
        b = a.copy()
        b[1] = 2*LIMIT
        with self.assertRaises(DiscoveryError):
            compare_vectors(a,b)


if __name__ == '__main__':
    unittest.main()
