"""B only: interrupt a real CLAP build, resume, then assemble a second release."""
import argparse
import json
from pathlib import Path
import time
from unittest.mock import patch

from restore_discovery_b import ASSETS, WORK
from build_discovery_index import build
from discovery_build import ClapTextEncoder, new_output, write_json
from discovery_index import require


def drill(directory):
    root = new_output(directory, 'b')
    job = root / 'job'
    bound = WORK / 'bound'

    def attempt(name):
        return build(bound / 'catalog.json', bound,
                     ASSETS / 'model/music_audioset_epoch_15_esc_90.14.pt',
                     ASSETS / 'hf-cache', root / name, 'mus072-' + name, job=job)

    encode = ClapTextEncoder.encode_audio
    def interrupt(encoder, waveforms):
        if len(list(job.glob('*.batch'))) == 4:
            raise InterruptedError('Injected encoding failure')
        return encode(encoder, waveforms)

    start = time.monotonic()
    with patch.object(ClapTextEncoder, 'encode_audio', interrupt):
        try:
            attempt('interrupted')
        except InterruptedError as error:
            require(str(error) == 'Injected encoding failure')
        else:
            raise RuntimeError('Fault not reached')
    report = {'interruption_ms': 1000 * (time.monotonic() - start)}
    require((root/'interrupted/failure.json').is_file() and not (root/'interrupted/manifest.json').exists())
    first = attempt('r1')
    second = attempt('r2')
    require(first['reused_batches'] == 4 and first['encoded_batches'] > 0
            and second['reused_batches'] == first['encoded_batches'] + 4 and second['encoded_batches'] == 0
            and first['feature_sha256'] == second['feature_sha256'])
    report.update(r1=first, r2=second)
    write_json(root/'build-drill.json', report)
    print(json.dumps(report))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    drill(parser.parse_args().directory)
