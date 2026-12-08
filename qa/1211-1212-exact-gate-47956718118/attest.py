"""Verify one exact candidate from hosted Actions run 47956718118."""
from datetime import datetime, timezone
from hashlib import sha256
import importlib.util
import json
from pathlib import Path, PurePosixPath
import re
import sys
from zipfile import ZipFile

RUN = 47956718118
NORMALIZER = Path('/workspace/scratch/comfyart-1193-hosted-gate/compare-artifacts.py')
BASELINE_JOB = 'https://github.com/ganjmeng/ComfyArt/actions/runs/47589009523/job/145890716712'
BASELINE_SOURCE = '9db927553255a86a232e4efd698da977db7cac9e'
OUTCOME = re.compile(r'^\S+ (UNIT|E2E): ((?:\d+ (?:passed|failed|skipped|deselected)(?:, )?)+) in ', re.M)


def attest(pin):
    spec = importlib.util.spec_from_file_location('normalize_gate', NORMALIZER)
    normalizer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(normalizer)
    baseline_manifest = normalizer.BASE.read_bytes()
    baseline = set(map(tuple, json.loads(baseline_manifest)['inherited_exact']))
    assert len(baseline) == 17

    archive_path = Path(pin['archive_path'])
    assert archive_path.stat().st_size == pin['bytes']
    assert sha256(archive_path.read_bytes()).hexdigest() == pin['sha256']
    with ZipFile(archive_path) as archive:
        assert archive.testzip() is None
        entries = {PurePosixPath(entry.filename).name: entry for entry in archive.infolist()}
        runtime = archive.read(entries['runtime.txt']).decode().splitlines()
        assert runtime[0].split()[:2] == [pin['source'], pin['tree']]
        stdout = archive.read(entries['stdout.log']).decode()
        observed = set()
        for bucket in normalizer.BUCKETS:
            observed.update(normalizer.parse_failures(bucket, archive.read(entries[bucket]).decode()))
        assert archive.read(entries['tsc.log']) == b''
        assert archive.read(entries['build.log'])

    outcomes = {stage: dict.fromkeys(('passed', 'failed', 'skipped'), 0) for stage in ('UNIT', 'E2E')}
    for stage, fields in OUTCOME.findall(stdout):
        for count, label in re.findall(r'(\d+) (passed|failed|skipped)', fields):
            outcomes[stage][label] += int(count)
    for stage in outcomes:
        collection = re.search(rf'{stage}: collected=(\d+) collect_exit=0', stdout)
        outcomes[stage]['collected'] = int(collection[1])
        observed_failed = sum(key[0] == stage for key in observed)
        assert outcomes[stage]['failed'] == observed_failed
        assert observed_failed > 0
    node_tests = int(re.search(r'UNIT node-unit: (\d+) tests', stdout)[1])
    gate_exit = int(re.search(r'GATE_EXIT=(\d+)', stdout)[1])
    assert 'TSC_OK' in stdout and 'BUILD_OK' in stdout and gate_exit == 1

    columns = ('stage', 'bucket', 'category', 'heading')
    serializable = lambda failures: [dict(zip(columns, key, strict=True)) for key in sorted(failures)]
    return {
        'verified_at_utc': datetime.now(timezone.utc).isoformat(timespec='seconds'),
        'pull_request': pin['pr'],
        'run_id': RUN,
        'job_url': f'https://github.com/ganjmeng/ComfyArt/actions/runs/{RUN}/job/{pin["job_id"]}',
        'variant': 'exact-candidate',
        'runtime': {key: pin[key] for key in ('source', 'tree', 'dist', 'official_dist_pin_utc')}
        | {'environment': runtime[1:]},
        'archive': {key: pin[key] for key in ('artifact_id', 'archive_path', 'bytes', 'sha256')}
        | {'sha256_verified': True, 'zip_crc_verified': True},
        'gate_exit': gate_exit,
        'outcomes': outcomes,
        'node_tests': node_tests,
        'tsc_passed': True,
        'build_passed': True,
        'baseline': {'job_url': BASELINE_JOB, 'source': BASELINE_SOURCE,
                     'manifest_sha256': sha256(baseline_manifest).hexdigest(), 'comparator': list(columns),
                     'expected': len(baseline), 'matched': len(observed & baseline),
                     'missing': serializable(baseline - observed), 'new': serializable(observed - baseline),
                     'matched_identities': serializable(observed & baseline)},
    }


pin = json.load(sys.stdin)
receipt = attest(pin)
output = Path(__file__).with_name(f'{pin["pr"]}-exact.receipt.json')
output.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + '\n')
print(output)
print({key: receipt['baseline'][key] for key in ('expected', 'matched', 'missing', 'new')})
