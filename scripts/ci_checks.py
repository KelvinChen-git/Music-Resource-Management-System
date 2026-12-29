"""Fail closed on missing, skipped or failed tests, including suites with exit code zero."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
import time
import unittest
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]


def python_tests():
    patterns = ('test_discovery*.py', 'test_real_discovery_catalog.py')
    suite = unittest.TestSuite()
    for pattern in patterns:
        for path in sorted((ROOT/'scripts').glob(pattern)):
            tests = unittest.defaultTestLoader.loadTestsFromName(path.stem)
            if not tests.countTestCases():
                raise RuntimeError('Empty test module: ' + path.stem)
            suite.addTests(tests)
    result = unittest.TextTestRunner().run(suite)
    return result.testsRun, len(result.failures) + len(result.errors) + len(result.unexpectedSuccesses), len(result.skipped)


def java_tests():
    reports = [ET.parse(f).getroot() for f in (ROOT/'music/target/surefire-reports').glob('TEST-*.xml')]
    expected = {f.stem for f in (ROOT/'music/src/test/java').rglob('*Test.java')}
    actual = {r.attrib['name'].split('.')[-1] for r in reports if int(r.attrib['tests']) > 0}
    if expected - actual:
        raise RuntimeError('Missing Surefire suites: ' + str(sorted(expected - actual)))
    def count(key):
        return sum(int(r.attrib[key]) for r in reports)
    return count('tests'), count('errors') + count('failures'), count('skipped')


def node_tests():
    paths = sorted((ROOT/'web/src').rglob('*.test.js'))
    if not paths:
        raise RuntimeError('No web tests')
    result = subprocess.run(['node', '--test', '--test-reporter=tap', *paths], text=True,
                            stdout=subprocess.PIPE, cwd=ROOT/'web')
    if result.returncode:
        print(result.stdout)
        raise RuntimeError('Web tests failed')
    stats = dict(re.findall(r'^# (tests|pass|fail|cancelled|skipped|todo) (\d+)$', result.stdout, re.M))
    return int(stats['tests']), int(stats['fail']) + int(stats['cancelled']), int(stats['skipped']) + int(stats['todo'])


if __name__ == '__main__':
    actions = {'java': java_tests, 'web': node_tests, 'python': python_tests}
    cli = argparse.ArgumentParser()
    cli.add_argument('suite', choices=actions)
    name = cli.parse_args().suite
    start = time.monotonic()
    tests, failures, skipped = actions[name]()
    print(json.dumps(dict(suite=name, tests=tests, failures=failures, skipped=skipped,
                          check_seconds=time.monotonic() - start)))
    sys.exit(int(not tests or failures > 0 or skipped > 0))
