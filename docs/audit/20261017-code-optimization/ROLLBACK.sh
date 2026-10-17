#!/usr/bin/env bash
# Only restore isolated document files; never touch firmware, COM/SWD or main.
set -euo pipefail
here="$(cd -- "$(dirname -- "$0")" && pwd)"
"$2" - "$here" "$1" <<'PY'
from pathlib import Path
import hashlib,json,sys,zipfile,os,stat,tempfile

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

here=Path(sys.argv[1]).resolve();raw=Path(sys.argv[2]).absolute();root=here.parents[2]
for p in [raw,*raw.parents]:
 if p.exists() and (p.is_symlink() or getattr(p.lstat(),'st_file_attributes',0)&0x400):raise SystemExit('reparse fixture rejected')
dst=raw.resolve();allowed=(root/'validation_runs').resolve()
if dst==allowed or not dst.is_relative_to(allowed):raise SystemExit('validation_runs child fixture required')
hashes=json.loads((here/'BASELINE_HASHES.json').read_text('utf8'))
restores=[]
with zipfile.ZipFile(here/'BASELINE_FILES.zip') as z:
 if set(z.namelist())!=set(hashes):raise SystemExit('baseline file set')
 for n,h in hashes.items():
  b=z.read(n);p=checked_target(dst/n,dst)
  if hashlib.sha256(b).hexdigest()!=h:raise SystemExit('baseline archive hash')
  restores.append((p,b))
# 所有目标和备份先通过，随后原子替换，不通过硬链接回写活动文件。
for p,b in restores:replace_bytes(p,b,dst)
for n,h in hashes.items():
 if hashlib.sha256((dst/n).read_bytes()).hexdigest()!=h:raise SystemExit('restore mismatch')
print('ROLLBACK_AUDIT_PASS documents=3 restored=pre_audit source_and_hardware_untouched')
PY
