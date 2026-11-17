"""Collect offline WiFi recovery evidence; never contacts a device."""
from pathlib import Path
import json
import re
import subprocess
import sys

root = Path(__file__).resolve().parents[3]
out = Path(__file__).resolve().parent
run = root / 'validation_runs/wifi_recovery_20261117'
base = '6a118c4'

def read(path):
    return json.loads(path.read_text('utf8'))

def write(name, value):
    (out / name).write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf8')

suite = read(run / 'full_review/results.json')
if len(suite) != 51 or any(x['exit'] for x in suite):
    raise SystemExit('Incomplete/failed full regression suite')
write('FULL_SUITE.json', suite)
special = read(run / 'full_review/wifi_recovery/results.json')
if special['result'] or len(special['cases']) != 29 or any(special['cases']):
    raise SystemExit('Special cases failed')
write('SPECIAL.json', special)
write('REVIEW_BASELINE.json', read(run / 'review_baseline/results.json'))
write('BASELINE.json', read(run / 'baseline_final/results.json'))
write('INITIAL_FAILURES.json', read(run / 'baseline/results.json'))
checks = []
for args in ([sys.executable, '-X', 'utf8', 'tools/check_release.py'],
             [sys.executable, '-X', 'utf8', 'tools/publish_firmware.py', '--check'],
             ['git', '-c', 'core.whitespace=blank-at-eol,blank-at-eof,space-before-tab,cr-at-eol', 'diff', '--check', base]):
    cp = subprocess.run(args, cwd=root, capture_output=True, text=True, encoding='utf8', errors='replace')
    checks.append(dict(command=subprocess.list2cmdline(args), exit=cp.returncode, output=cp.stdout + cp.stderr))
    if cp.returncode:
        raise SystemExit(checks[-1])
write('CHECKS.json', checks)
dist = root / 'F407Project/Bootloader/release'
build = read(dist / 'BUILD_MANIFEST.json')
previous = json.loads(subprocess.check_output(['git', 'show', base + ':F407Project/Bootloader/release/BUILD_MANIFEST.json'], cwd=root))
changed = sorted(set(build['source_sha256']) | set(previous['source_sha256']))
changed = [p for p in changed if build['source_sha256'].get(p) != previous['source_sha256'].get(p)]
logs = {}
for board in ('F407Project', '103wit', '103arm'):
    log = (dist / (board + '_rebuild.log')).read_text(errors='replace')
    if '0 Error(s), 0 Warning(s)' not in log:
        raise SystemExit('Unclean build: ' + board)
    logs[board] = log
link_map = (root / 'F407Project/MDK-ARM/F407Project/F407Project.map').read_text(errors='replace')
size = {key: int(re.search(pattern, link_map)[1]) for key, pattern in (
    ('rom', r'Total ROM Size .*?\s+(\d+) \('), ('ram', r'Total RW  Size .*?\s+(\d+) \('))}
write('BUILD.json', dict(version=build['package_version'], source_changes=changed, logs=logs,
                        command='.venv-test/Scripts/python.exe -X utf8 F407Project/Bootloader/build_release.py',
                        package_log=(run / 'build_review.log').read_text('utf8', errors='replace'),
                        artifacts=build['artifacts'], f407_link_size=size,
                        source_count=len(build['source_sha256']), physical_IO=0, installed=False))
if list(root.glob('*.o')):
    raise SystemExit('Unexpected root objects')
print('WIFI_RECOVERY_EVIDENCE_PASS groups=51 version=' + str(build['package_version']) + ' physical_IO=0')
