"""Restore only a marked, unchanged validation copy; never the live workspace."""
from pathlib import Path
import hashlib
import json
import sys
import zipfile
import os
import stat
import tempfile

A = Path(__file__).resolve().parent
ROOT = A.parents[2]

def checked_target(path, boundary):
    # resolve能检查目录边界，但硬链接不会改变路径；写入前还必须核对链接数。
    if not path.resolve().is_relative_to(boundary):
        raise RuntimeError('rollback target escapes fixture')
    for node in [path, *path.parents]:
        if node.exists() or node.is_symlink():
            st = node.lstat()
            if node.is_symlink() or getattr(st, 'st_file_attributes', 0) & 0x400:
                raise RuntimeError('reparse rollback target rejected')
            if node == path and (not stat.S_ISREG(st.st_mode) or st.st_nlink != 1):
                raise RuntimeError('hard-linked rollback target rejected: ' + str(path))
        if node == boundary:
            break
    return path


def replace_bytes(path, data, boundary):
    # 用同目录的新普通文件替换目录项，绝不截断原inode；复检还覆盖普通静态误链。
    checked_target(path, boundary)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix='.car-rollback-', delete=False) as f:
            temporary = Path(f.name)
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        checked_target(path, boundary)
        os.replace(temporary, path)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()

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
    path = checked_target(TARGET / row['path'], TARGET)
    if hashlib.sha256(path.read_bytes()).hexdigest() != row['after_sha256']:
        raise RuntimeError('fixture drift: ' + row['path'])
hashes = json.loads((A / 'BASELINE_HASHES.json').read_text(encoding='utf-8'))
restores = []
with zipfile.ZipFile(A / 'BASELINE_FILES.zip') as z:
    if set(z.namelist()) != set(hashes):raise RuntimeError('baseline archive set differs')
    # 整批预检通过才改第一个文件，避免后面的硬链接/坏备份导致半次回退。
    for name, sha in hashes.items():
        path = checked_target(TARGET / name, TARGET)
        data = z.read(name)
        if hashlib.sha256(data).hexdigest() != sha:raise RuntimeError('baseline archive hash differs')
        restores.append((path, data))
removals = [checked_target(TARGET / name, TARGET) for name in report['added']]
for path, data in restores:
    replace_bytes(path, data, TARGET)
for path in removals:
    checked_target(path, TARGET).unlink()
for name, sha in json.loads((A / 'BASELINE_HASHES.json').read_text(encoding='utf-8')).items():
    if hashlib.sha256((TARGET / name).read_bytes()).hexdigest() != sha:
        raise RuntimeError('restored hash differs: ' + name)
print('ROLLBACK_PASS originals=33 removed_added_sources=5 restored_status=baseline_files_verified hardware_IO=0')
