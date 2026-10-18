"""Read-only delivery evidence check; never opens a serial port."""
from pathlib import Path
import hashlib
import json
import subprocess
import zipfile

A = Path(__file__).resolve().parent
ROOT = A.parents[2]


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def main():
    manifest = json.loads((A/'MODIFIED_FILE.json').read_text('utf-8'))
    require(len(manifest['files']) == 9, 'payload set differs')
    for row in manifest['files']:
        require(sha((ROOT/row['path']).read_bytes()) == row['after_sha256'], row['path'])
    hashes = json.loads((A/'BASELINE_HASHES.json').read_text('utf-8'))
    with zipfile.ZipFile(A/'BASELINE_FILES.zip') as archive:
        require(set(archive.namelist()) == set(hashes), 'original archive set')
        for name, value in hashes.items():
            require(sha(archive.read(name)) == value, 'original '+name)
    results = json.loads((A/'RESULTS.json').read_text('utf-8'))
    require(len(results) == 15, 'results missing')
    for row in results:
        require(row['exit'] == row.get('expected_exit', 0 if row['stage'] != 'HARDLINK_NEGATIVE' else 1),
                'unexpected result '+row['stage'])
    by_stage = {row['stage']: row for row in results}
    require('Ran 393 tests' in by_stage['PC_NORMAL']['output'], 'normal PC count')
    require('Ran 393 tests' in by_stage['PC_OO']['output'], 'optimized PC count')
    require('Ran 378 tests' in by_stage['RESTORED_PC']['output'], 'restored count')
    require('RAW_LOG_ROLLBACK_PASS restored=7 removed=2 fixture_verified=1' in by_stage['ROLLBACK']['output'],
            'rollback not demonstrated')
    require(by_stage['HARDLINK_NEGATIVE']['result'] == 'all9_and_external_unchanged=1', 'hardlink evidence')
    require(sha((ROOT/'F407Project/MDK-ARM/F407Project.uvprojx').read_bytes()) ==
            'cff137b3b96925b0379789c79479ba5eeec9744d954ce165acffad376fe6b344', 'user Keil changed')
    # 保持旧固件不可变，不用修改其manifest来掩盖PC源码快照变化。
    subprocess.run(['git', 'diff', '--exit-code', manifest['base_commit'], '--',
                    '103wit', '103arm', 'F407Project', '固件',
                    ':(exclude)F407Project/MDK-ARM/F407Project.uvprojx'], cwd=ROOT, check=True)
    for name in ('MODIFIED_FILE.json', 'DIFF_FILE.patch', 'VERIFICATION.txt', 'ROLLBACK.sh'):
        path = A/name
        print('REOPENED', path, 'SHA256', sha(path.read_bytes()))
    print('RAW_LOG_DELIVERY_PASS payload=9 originals=7 added=2 PC=393 rollback_oldPC=378 firmware_unchanged=1 physical_IO=0')


if __name__ == '__main__':
    main()
