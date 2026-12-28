"""B-only Linux loopback: fixed vs guarded real Java searches, serial then open-loop."""
import csv
import logging
import os
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from bench.discovery.cache_probe import (ROOT, VERSION, MODEL_VERSION, DiscoveryIndex, ClapTextEncoder,
    verified_state, worker, read_events, join, query, run_load, file_hash, write_json, require,
    private_path, strict_json)
from bench.discovery.padding_probe import compare_results, fetch
from bench.discovery.stability_probe import BANK, cases
from bench.discovery.probe import percentile
from discovery_build import runtime_identity

ARMS = ('fixed', 'guarded')
CP4 = ROOT/'docs/verification/MUS-071-CP4.json'


def schedule(tokenize, run):
    source = strict_json(CP4.read_bytes())
    require(file_hash(BANK) == source['bank_sha256'])
    plan = cases(tokenize)
    require(write_json(run/'plan.json', plan) == source['plan_sha256'])
    # Interleave languages and rotate the order of the three lengths every six triples.
    accepted = {(offset, lang, target):(prompt, len(ids))
                for lang, offset, target, prompt, ids in plan if target <= 256}
    ordered = []
    for offset in range(5):
        for lang in ('en', 'zh', 'ja', 'ko', 'fr', 'es'):
            for i in range(3):
                target = (1, 96, 192)[(offset+i) % 3]
                prompt, length = accepted[offset, lang, target]
                ordered.append((lang, offset, target, prompt, length))
    require(len({r[3] for r in ordered}) == 90)
    return ordered


def cpu():
    # Per-process user + system time. Include Python orchestration, not child k6.
    out = {'python':time.process_time()}
    for name, key in [('java', 'B_JAVA_PID'), ('mysql', 'B_DB_PID')]:
        fields = Path(f"/proc/{int(os.environ[key])}/stat").read_text().rsplit(')', 1)[1].split()
        out[name] = (int(fields[11])+int(fields[12])) / os.sysconf('SC_CLK_TCK')
    return out


def compact(results):
    return [{k:r[k] for k in ('track_id','score','segments')} for r in results]


def measure_load(run, arm, token, pins, plan):
    folder = run/arm
    start = cpu()
    then = time.perf_counter()
    samples, stats = run_load(folder, token, pins, run.parent/'k6', plan=plan,
                              duration=60, rate=2, capture_ranks=True)
    wall = time.perf_counter()-then
    used = {k:round(v-start[k], 6) for k,v in cpu().items()}
    require(all(v >= 0 for v in used.values()))
    stats.update(cpu_seconds=used, wall_s=wall, samples_sha256=file_hash(folder/'samples.log'),
                 k6_sha256=file_hash(folder/'summary.json'))
    require(not stats['dropped_iterations'] and 120 <= len(samples) <= 121)
    return sorted(samples, key=lambda s:s['iteration']), stats


def collect(run, arm, phase, samples, plan, serial, seen):
    events = read_events(run/'java.log', run/'worker.log')
    joined = join(samples, events, seen)
    require(joined['busy_503'] == sum(not s['ok'] for s in samples), 'Unexpected error or missing trace')
    rows = []
    for i, sample in enumerate(samples):
        require(sample['iteration'] == sample['query'] == i)
        lang, offset, target, _, length = plan[i % len(plan)]
        trace = events['worker'][sample['id']]
        ok = sample['ok']
        row = dict(phase=phase, arm=arm, i=i, lang=lang, offset=offset, target=target, tokens=length,
                   status=sample['status'], ms=sample['ms'], busy=int(not ok),
                   recheck='', encoding_ms='', score_error='')
        if ok:
            require(trace['text_cache'] == 'off' and type(trace['fixed_recheck']) is bool)
            require(not trace['fixed_recheck'] or arm == 'guarded')
            error = compare_results(compact(serial['fixed'][i % len(plan)]['results']), sample['ranks'])
            row.update(recheck=int(trace['fixed_recheck']),
                       encoding_ms=sample['stages']['query_encoding'], score_error=error)
        rows.append(row)
    return rows, joined


def serial_run(token, plan, pins):
    samples = []
    for i, (_, _, _, prompt, _) in enumerate(plan):
        data, ms = fetch(token, prompt)
        results = data['results']
        require({r['track_id']:dict(sha=r['content_sha256'], duration=r['duration_ms'])
                 for r in results} == pins)
        samples.append(dict(iteration=i, query=i, ok=True, status=200, id=data['request_id'],
                            ms=round(ms, 4), stages=data['timings_ms'], results=results, ranks=compact(results)))
    return samples


def main():
    run = private_path(Path(os.environ['B_RUN']), 'b', directory=True)
    assets = ROOT/'.local/b/mus068/assets'
    manifest = run.parent/'index-01/manifest.json'
    index = DiscoveryIndex(manifest)
    require(index.meta['index_version'] == VERSION and index.meta['model_version'] == MODEL_VERSION)
    require(index.meta['feature_sha256'] == strict_json(CP4.read_bytes())['real']['feature_sha256'])
    logger = logging.getLogger('sonora.discovery')
    logger.addHandler(logging.FileHandler(run/'worker.log', mode='x'))
    logger.setLevel(logging.INFO)
    logger.propagate = False
    encoder = ClapTextEncoder(assets/'model/music_audioset_epoch_15_esc_90.14.pt', assets/'hf-cache')
    encoder.verify_index(index)
    plan = schedule(encoder.sdk.tokenize, run)
    pins = {tid:dict(sha=r['content_sha256'], duration=r['duration_ms']) for tid,r in index.tracks.items()}
    require(len(pins) == 2)
    cpu()
    rows, serial, summary, seen = [], {}, {}, set()
    for phase in ('serial', 'load'):
        for arm in (ARMS if phase == 'serial' else ARMS[::-1]):
            encoder.trim_padding = arm == 'guarded'
            with worker(index, encoder, 0):
                _, actors, tracks = verified_state(os.environ['B_MYSQL'])
                require(set(tracks) == set(pins))
                token = actors['reader'][1]
                for i in range(4):
                    query(token, i)
                if phase == 'serial':
                    samples = serial[arm] = serial_run(token, plan, pins)
                    stats = dict(p95_ms=percentile([s['ms'] for s in samples], 95))
                    if arm == 'guarded':
                        for a,b in zip(serial['fixed'], samples, strict=True):
                            compare_results(a['results'], b['results'])
                else:
                    texts = [plan[i % len(plan)][3] for i in range(121)]
                    samples, stats = measure_load(run, arm, token, pins, texts)
            batch, joined = collect(run, arm, phase, samples, plan, serial, seen)
            stats.update(joined, rechecks=sum(r['recheck'] == 1 for r in batch),
                         max_score_error=max(r['score_error'] for r in batch if r['status'] == 200))
            rows.extend(batch)
            summary[phase+'_'+arm] = stats
            write_json(run/(phase+'-'+arm+'.json'), stats)
            print(phase, arm, len(batch), stats['busy_503'], stats['rechecks'], stats['p95_ms'], flush=True)
    encoder.verify_assets()
    with (run/'rows.csv').open('x', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0], lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)
    write_json(run/'summary.json', dict(measures=summary, runtime=runtime_identity(),
               rows_sha256=file_hash(run/'rows.csv'), bank_sha256=file_hash(BANK),
               plan_sha256=file_hash(run/'plan.json'), index_version=VERSION, model_version=MODEL_VERSION,
               manifest_sha256=file_hash(manifest), feature_sha256=index.meta['feature_sha256'],
               private_logs={name:file_hash(run/name) for name in ('java.log','worker.log')}))


if __name__ == '__main__':
    main()
