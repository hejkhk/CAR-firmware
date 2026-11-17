"""Collect existing offline evidence, verify final source/package; no board IO."""
from pathlib import Path
import json
import re
import subprocess
import sys

root = Path(__file__).resolve().parents[3]
out = Path(__file__).resolve().parent
run = root / 'validation_runs/runtime_20261116'

def write(name, data):
    (out / name).write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf8')

def read(path):
    return json.loads(path.read_text('utf8'))

final = read(run / 'full_final/results.json')
if len(final) != 50 or any(row['exit'] for row in final):
    raise SystemExit('Full final suite is incomplete or failed')
write('FULL_SUITE.json', final)
write('SPECIAL.json', read(run / 'full_final/runtime_budget/results.json'))
write('BASELINE.json', read(run / 'final_baseline/results.json'))
write('INITIAL_FAILURES.json', {
    'fixture_warnings': read(run / 'new/results.json'),
    'pre_package_suite': [row for row in read(run / 'full/results.json') if row['exit']],
    'explanation': 'Unused fixture variables rejected as warnings first; then old package/version/source snapshot detected before rebuild finished. No assertion was weakened.'})

checks = []
for args in ([sys.executable, '-X', 'utf8', 'tools/check_release.py'],
             [sys.executable, '-X', 'utf8', 'tools/publish_firmware.py', '--check'],
             ['git', '-c', 'core.whitespace=blank-at-eol,blank-at-eof,space-before-tab,cr-at-eol', 'diff', '--check', '90b6f85']):
    cp = subprocess.run(args, cwd=root, capture_output=True, text=True, encoding='utf8', errors='replace')
    checks.append(dict(command=subprocess.list2cmdline(args), exit=cp.returncode, output=cp.stdout+cp.stderr))
    if cp.returncode:
        raise SystemExit(checks[-1])
write('CHECKS.json', checks)

dist = root / 'F407Project/Bootloader/release'
build = read(dist / 'BUILD_MANIFEST.json')
before = json.loads(subprocess.check_output(['git', 'show', '90b6f85:F407Project/Bootloader/release/BUILD_MANIFEST.json'], cwd=root))
changed = sorted(set(build['source_sha256']) | set(before['source_sha256']))
changed = [p for p in changed if build['source_sha256'].get(p) != before['source_sha256'].get(p)]
logs = {}
for board in ('F407Project', '103wit', '103arm'):
    log = (dist / (board + '_rebuild.log')).read_text(errors='replace')
    if '0 Error(s), 0 Warning(s)' not in log:
        raise SystemExit('Build log not clean: ' + board)
    logs[board] = log
map_text = (root / 'F407Project/MDK-ARM/F407Project/F407Project.map').read_text(errors='replace')
size = {key: int(re.search(pattern, map_text)[1]) for key, pattern in (
    ('rom', r'Total ROM Size .*?\s+(\d+) \('), ('ram', r'Total RW  Size .*?\s+(\d+) \('))}
write('BUILD.json', dict(command='.venv-test/Scripts/python.exe -X utf8 F407Project/Bootloader/build_release.py',
    version=build['package_version'], source_changes=changed, logs=logs, artifacts=build['artifacts'],
    f407_link_size=size, source_count=len(build['source_sha256']), physical_IO=0,
    linked_firmware_not_installed=True))
if list(root.glob('*.o')):
    raise SystemExit('Unexpected root .o files')
print('EVIDENCE_PASS groups=50 version=' + str(build['package_version']) + ' physical_IO=0 root_objects=0')
