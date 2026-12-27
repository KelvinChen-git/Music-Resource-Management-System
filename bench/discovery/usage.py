"""Local Linux sampler for a B probe. No command lines or environment captured."""
import argparse
import json
import os
from pathlib import Path
import time

from probe import private_path, require, strict_json, write_json

SERVICES = ('java', 'worker', 'mysql')


def sample(pid):
    # /proc/stat's comm is parenthesized and may itself contain spaces or ')'.
    stat = Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()
    return stat[19], dict(cpu_s=(int(stat[11])+int(stat[12])) / os.sysconf('SC_CLK_TCK'),
                          rss_KiB=int(stat[21])*os.sysconf('SC_PAGE_SIZE')/1024)


def capture(pids, output, seconds):
    require(all(pid > 0 for pid in pids.values()) and len(set(pids.values())) == len(SERVICES))
    start_times = {}
    deadline = time.monotonic() + seconds
    with output.open('x') as log:
        while time.monotonic() < deadline:
            row = {'clock': time.monotonic()}
            for name, pid in pids.items():
                stamp, row[name] = sample(pid)
                require(start_times.setdefault(name, stamp) == stamp, 'Process restarted')
            print(json.dumps(row), file=log, flush=True)
            time.sleep(0.5)


def summarize(path):
    rows = [strict_json(line) for line in path.read_text().splitlines()]
    require(len(rows) > 1 and all(a['clock'] < b['clock'] for a,b in zip(rows,rows[1:])))
    seconds = rows[-1]['clock'] - rows[0]['clock']
    data = dict(samples=len(rows), duration_s=round(seconds,3))
    for name in SERVICES:
        cpu = [row[name]['cpu_s'] for row in rows]
        require(all(a <= b for a,b in zip(cpu,cpu[1:])), 'CPU counter reset')
        data[name] = dict(mean_cores=round((cpu[-1]-cpu[0])/seconds,4),
                          peak_sampled_rss_MiB=round(max(r[name]['rss_KiB'] for r in rows)/1024,2))
    return data


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', type=Path, required=True)
    parser.add_argument('--pids', nargs=3, type=int, metavar=('JAVA','WORKER','MYSQL'))
    parser.add_argument('--seconds', type=int, default=300)
    args = parser.parse_args()
    os.umask(0o077)
    run = private_path(args.run, 'b', directory=True)
    path = private_path(run/'usage.jsonl', 'b')
    if args.pids:
        require(2 <= args.seconds <= 3600)
        capture(dict(zip(SERVICES,args.pids)), path, args.seconds)
    result = summarize(path)
    write_json(run/'usage.json', result)
    print(json.dumps(result))
