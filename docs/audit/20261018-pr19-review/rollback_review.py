from pathlib import Path
import hashlib,json,os,stat,sys,tempfile,zipfile
A=Path(__file__).resolve().parent
ROOT=A.parents[2]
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

def main(target):
    raw=Path(target).absolute()
    for p in [raw,*raw.parents]:
        if p.exists() and (p.is_symlink() or getattr(p.lstat(),'st_file_attributes',0)&0x400):raise RuntimeError('reparse fixture rejected')
    dst=raw.resolve();allowed=(ROOT/'validation_runs').resolve()
    if dst==allowed or not dst.is_relative_to(allowed):raise RuntimeError('validation_runs child required')
    if (dst/'.CAR_PR19_REVIEW2').read_text()!='d13f0e8-review2':raise RuntimeError('fixture marker differs')
    report=json.loads((A/'MODIFIED_FILE.json').read_text(encoding='utf-8'))
    for row in report['files']:
        p=checked_target(dst/row['path'],dst)
        if hashlib.sha256(p.read_bytes()).hexdigest()!=row['after_sha256']:raise RuntimeError('fixture drift')
    hashes=json.loads((A/'BASELINE_HASHES.json').read_text(encoding='utf-8'));restores=[]
    with zipfile.ZipFile(A/'BASELINE_FILES.zip') as z:
        if set(z.namelist())!=set(hashes):raise RuntimeError('archive set differs')
        for n,h in hashes.items():
            b=z.read(n);p=checked_target(dst/n,dst)
            if hashlib.sha256(b).hexdigest()!=h:raise RuntimeError('archive hash differs')
            restores.append((p,b))
    removals=[checked_target(dst/n,dst) for n in report['added']]
    for p,b in restores:replace_bytes(p,b,dst)
    for p in removals:checked_target(p,dst).unlink()
    if any(hashlib.sha256((dst/n).read_bytes()).hexdigest()!=h for n,h in hashes.items()):raise RuntimeError('restore mismatch')
    print('REVIEW2_ROLLBACK_PASS restored='+str(len(hashes))+' removed='+str(len(removals))+' fixture_verified=1')

if __name__=='__main__':main(sys.argv[1])
