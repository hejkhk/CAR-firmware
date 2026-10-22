"""仅对独立标记副本恢复本批文件；拒绝仓库及哈希不匹配的副本。"""
import hashlib
import json
from pathlib import Path
import sys
import zipfile


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


here = Path(__file__).resolve().parent
root = Path(sys.argv[1]).resolve()
require((root / '.audit-fixture').read_text().strip() == 'unused_code_20261023', 'wrong fixture')
require(not (root / '.git').exists(), 'rollback copy must not be a git checkout')
files = json.loads((here / 'DELTA.json').read_text(encoding='utf8'))['files']
# 先验证全部文件，防止部分恢复后才遇到被用户修改的文件。
for item in files:
    path = (root / item['path']).resolve()
    require(root in path.parents, 'path escaped fixture')
    require(hashlib.sha256(path.read_bytes()).hexdigest() == item['after'], item['path'])
with zipfile.ZipFile(here / 'BASELINE_FILES.zip') as archive:
    for item in files:
        if item['before'] is not None:
            require(hashlib.sha256(archive.read(item['path'])).hexdigest() == item['before'], 'bad baseline')
    for item in files:
        path = root / item['path']
        if item['before'] is None:
            path.unlink()
        else:
            path.write_bytes(archive.read(item['path']))
for item in files:
    path = root / item['path']
    require(not path.exists() if item['before'] is None else
            hashlib.sha256(path.read_bytes()).hexdigest() == item['before'], 'restore mismatch')
print('ROLLBACK_HASH_MATCH', len(files))
