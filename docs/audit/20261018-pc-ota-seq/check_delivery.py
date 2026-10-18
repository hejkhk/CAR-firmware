"""Verify this PC repair and read-only device evidence; no hardware IO."""
from pathlib import Path
import hashlib
import json
import subprocess
import zipfile

A = Path(__file__).resolve().parent
ROOT = A.parents[2]


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def main():
    manifest = json.loads((A/'MODIFIED_FILE.json').read_text('utf-8'))
    require(len(manifest['files']) == 7, 'payload differs')
    for row in manifest['files']:
        require(sha((ROOT/row['path']).read_bytes()) == row['after_sha256'], row['path'])
    hashes = json.loads((A/'BASELINE_HASHES.json').read_text('utf-8'))
    require(len(hashes) == 6 and len(manifest['added']) == 1, 'original/new count')
    with zipfile.ZipFile(A/'BASELINE_FILES.zip') as archive:
        require(set(archive.namelist()) == set(hashes), 'original archive set')
        for name, value in hashes.items():
            require(sha(archive.read(name)) == value, 'original '+name)
    rows = json.loads((A/'RESULTS.json').read_text('utf-8'))
    require(len(rows) == 21, 'results missing')
    for row in rows:
        require(row['exit'] == row['expected_exit'], 'failed '+row['stage'])
    stages = {row['stage']: row for row in rows}
    for name in ('FINAL_PC_NORMAL', 'FINAL_PC_OO'):
        require('Ran 400 tests' in stages[name]['output'], 'PC count')
    require('Ran 393 tests' in stages['RESTORED_PC']['output'], 'old PC count')
    require('OTA_SEQUENCE tests=7 failures=6 errors=0' in stages['FINAL_BASELINE']['output'], 'baseline')
    require('OTA_SEQUENCE tests=7 failures=0 errors=0' in stages['FINAL_MODIFIED']['output'], 'modified')
    require('OTA_SEQ_ROLLBACK_PASS restored=6 removed=1 fixture_verified=1' in
            stages['FINAL_ROLLBACK']['output'], 'rollback not verified')
    require(stages['FINAL_HARDLINK']['result'] == 'all7_and_external_unchanged=1', 'hardlink evidence')
    device = json.loads((A/'DEVICE_READONLY_STATUS.json').read_text('utf-8'))
    staging = json.loads((A/'DEVICE_STAGING_READONLY.json').read_text('utf-8'))['result']
    require(device['status']['decoded']['build'] == 20261017, 'observed device version')
    require(staging['staged'] == 27648 and staging['image_size'] == 64588 and
            staging['verified'] == 0 and staging['errors'] == 0, 'observed partial staging')
    require(sha((ROOT/'F407Project/MDK-ARM/F407Project.uvprojx').read_bytes()) ==
            'cff137b3b96925b0379789c79479ba5eeec9744d954ce165acffad376fe6b344', 'user Keil changed')
    subprocess.run(['git', 'diff', '--exit-code', manifest['base_commit'], '--',
                    '103wit', '103arm', 'F407Project', '固件',
                    ':(exclude)F407Project/MDK-ARM/F407Project.uvprojx'], cwd=ROOT, check=True)
    subprocess.run(['git', 'apply', '--reverse', '--check', '--unidiff-zero',
                    str(A/'DIFF_FILE.patch')], cwd=ROOT, check=True)
    for name in ('MODIFIED_FILE.json', 'DIFF_FILE.patch', 'VERIFICATION.txt', 'ROLLBACK.sh'):
        path = A/name
        print('REOPENED', path, 'SHA256', sha(path.read_bytes()))
    print('OTA_SEQ_DELIVERY_PASS PC=400 feature=7 original=6 added=1 rollback_verified=1 device_readonly=1 hardware_update=0')


if __name__ == '__main__':
    main()
