"""Measure read-only, unchanged deployment wall time on a real host."""
import argparse
import os
from pathlib import Path
import statistics
import subprocess
import time


def main():
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dest', required=True, type=Path, help='Already deployed runtime directory')
    parser.add_argument('--source', type=Path, default=root / 'webserver')
    parser.add_argument('--script', type=Path, default=root / 'deploy-webserver.bash')
    parser.add_argument('--runs', type=int, default=7)
    parser.add_argument('--warmups', type=int, default=1)
    args = parser.parse_args()
    if args.runs < 1 or args.warmups < 0:
        parser.error('runs must be positive and warmups nonnegative')
    command = ['bash', str(args.script.resolve()), '--source', str(args.source.resolve()),
               '--dest', str(args.dest.resolve()), '--dry-run']
    environment = dict(os.environ, PYTHONDONTWRITEBYTECODE='1')
    print(f'Host: {os.uname().nodename} ({os.uname().machine})', flush=True)
    print(f'Source: {args.source.resolve()}\nDestination: {args.dest.resolve()}', flush=True)
    print(f'Warmups: {args.warmups}; measured runs: {args.runs}', flush=True)
    times = []
    for iteration in range(args.warmups + args.runs):
        start = time.perf_counter()
        result = subprocess.run(command, env=environment, capture_output=True, text=True)
        elapsed = (time.perf_counter() - start) * 1000
        if result.returncode or 'Changes: 0' not in result.stdout.splitlines():
            print(result.stdout, end='')
            print(result.stderr, end='')
            parser.exit(1, 'Benchmark requires a successful unchanged deployment; no changes applied.\n')
        if iteration >= args.warmups:
            times.append(elapsed)
            print(f'Run {len(times):2d}: {elapsed:.2f} ms', flush=True)
    print(f'Median: {statistics.median(times):.2f} ms; min: {min(times):.2f} ms; max: {max(times):.2f} ms')


if __name__ == '__main__':
    main()
