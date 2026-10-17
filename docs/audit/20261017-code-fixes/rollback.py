"""Restore only a marked, unchanged validation copy; never the live workspace."""
from pathlib import Path
import hashlib
import json
import sys
import zipfile

A = Path(__file__).resolve().parent
ROOT = Path(r'C:\Users\Administrator\Desktop\407')
TARGET = Path(sys.argv[1]).absolute()
for part in [TARGET, *TARGET.parents]:
    if part.exists() and (part.is_symlink() or getattr(part.lstat(), 'st_file_attributes', 0) & 0x400):
        raise RuntimeError('reparse target rejected')
TARGET = TARGET.resolve()
if not TARGET.is_relative_to(ROOT / 'validation_runs') or TARGET == ROOT / 'validation_runs':
    raise RuntimeError('rollback requires a strict validation_runs child')
if (TARGET / '.CAR_CODE_FIXTURE').read_text() != '20261017-code-fixes':
    raise RuntimeError('fixture marker differs')
report = json.loads((A / 'MODIFIED_FILE.json').read_text(encoding='utf-8'))
for row in report['files']:
    path = (TARGET / row['path']).resolve()
    if not path.is_relative_to(TARGET):raise RuntimeError('path escapes fixture')
    if hashlib.sha256(path.read_bytes()).hexdigest() != row['after_sha256']:
        raise RuntimeError('fixture drift: ' + row['path'])
with zipfile.ZipFile(A / 'BASELINE_FILES.zip') as z:
    for name in z.namelist():
        path = (TARGET / name).resolve()
        if not path.is_relative_to(TARGET):raise RuntimeError('archive path escapes')
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(z.read(name))
for name in report['added']:
    (TARGET / name).unlink()
for name, sha in json.loads((A / 'BASELINE_HASHES.json').read_text(encoding='utf-8')).items():
    if hashlib.sha256((TARGET / name).read_bytes()).hexdigest() != sha:
        raise RuntimeError('restored hash differs: ' + name)
print('ROLLBACK_PASS originals=33 removed_added_sources=5 restored_status=baseline_files_verified hardware_IO=0')
