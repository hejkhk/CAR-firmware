"""将已验构建输出发布到根目录固件；不连接设备，不删除未知文件。"""
from pathlib import Path
import argparse
import hashlib
import json
import stat
import struct

from check_release import check_release

NAMES = ('F407', 'F103_IMU', 'F103_ARM')
PAYLOADS = {name + suffix for name in NAMES
            for suffix in ('_OTA.bin', '_BOOT.hex', '_FIRST_INSTALL.hex')}


def require(ok, message):
    if not ok: raise ValueError(message)


def guard(path):
    # 先检查原始路径和父级；不得先resolve消除junction，再写到仓库外。
    for entry in reversed((path, *path.parents)):
        try: value = entry.lstat()
        except FileNotFoundError: continue
        require(not stat.S_ISLNK(value.st_mode) and
                not getattr(value, 'st_file_attributes', 0) & 0x400,
                'reparse point: ' + str(entry))


def checked_root(root):
    root = Path(root)
    require(not root.drive or root.is_absolute(), 'drive-relative root is unsupported')
    if not root.is_absolute(): root = Path.cwd() / root
    guard(root)
    require(root.is_dir(), 'missing repository root')
    return root.resolve()


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + '\n').encode('utf8')


def hashes(files):
    return {name: dict(size=len(data), sha256=hashlib.sha256(data).hexdigest())
            for name, data in sorted(files.items())}


def plan(root):
    dist = root / 'F407Project/Bootloader/release'
    for name in PAYLOADS | {'SHA256.json', 'BUILD_MANIFEST.json'}: guard(dist / name)
    manifest = json.loads((dist / 'SHA256.json').read_text('utf8'))
    build_bytes = (dist / 'BUILD_MANIFEST.json').read_bytes()
    build = json.loads(build_bytes)
    require(set(manifest) == PAYLOADS and build['artifacts'] == manifest, 'source artifact set mismatch')
    files, ota, stlink = {}, {}, {}
    version = build['package_version']
    require(type(version) is int and 0 <= version <= 0xffffffff, 'invalid package version')
    for name in sorted(PAYLOADS):
        data = (dist / name).read_bytes()
        require(hashes({name: data})[name] == manifest[name], 'source payload hash mismatch: ' + name)
        folder = 'OTA' if name.endswith('_OTA.bin') else 'STLink'
        files[folder + '/' + name] = data
        (ota if folder == 'OTA' else stlink)[name] = manifest[name]
    for target, name in enumerate(NAMES):
        data = files['OTA/' + name + '_OTA.bin']
        base = 0x08020000 if target == 0 else 0x08002000
        require(len(data) >= 24 and struct.unpack_from('<4I', data, len(data)-16) ==
                (0x3241544f, target, base, version), 'OTA target/version mismatch')
    files['OTA/SHA256.json'] = encoded(ota)
    files['STLink/SHA256.json'] = encoded(stlink)
    files['BUILD_MANIFEST.json'] = build_bytes
    files['README.md'] = (f'# 固件下载与更新\n\n当前候选包版本：**{version}**；尚未实机验收。\n\n'
        '## PC上位机升级\n\n用 F407 板载 USB 连接上位机（WiFi 不支持烧录）。打开 OTA 文件夹，选择对应目标的 *_OTA.bin。上位机会自动识别目标和版本；'
        '先读取设备当前版本，再确认烧录，不手填版本号。\n\n'
        '## ST-Link首次安装\n\nSTLink内的*_FIRST_INSTALL.hex用于首次安装完整Bootloader+应用；'
        '*_BOOT.hex只含Bootloader。不要把HEX当作PC升级文件。\n\n'
        'OTA与STLink各有自己的SHA256.json；根SHA256.json覆盖全部交付文件。'
        'BUILD_MANIFEST.json原样保留构建源指纹。内部F407Project/Bootloader/release是构建输出，'
        '日常只使用本文件夹。重新构建会自动刷新本目录，不删除未知资料。\n\n'
        '本说明不是第二份系统交接；完整项目说明见../交接文档.md。\n').encode('utf8')
    return files, version


def user_log(relative):
    # Unmanaged operator recordings are never published, overwritten or deleted.
    return relative.startswith('OTA/') and relative.count('/') == 1 and relative.endswith('.jsonl')


def destination(root, names):
    top = root / '固件'
    guard(top)
    if top.exists():
        require(top.is_dir(), 'firmware entry is not a directory')
        pending = list(top.iterdir())
        while pending:
            path = pending.pop(); guard(path)
            relative = path.relative_to(top).as_posix()
            if path.is_dir():
                require(relative in {'OTA', 'STLink'}, 'unknown firmware directory: ' + relative)
                pending.extend(path.iterdir())
            else:
                require(path.is_file() and (relative in names or user_log(relative)), 'unknown firmware file: ' + relative)
    return top


def verify_delivery(root):
    root = checked_root(root); files, version = plan(root)
    files['SHA256.json'] = encoded(hashes(files))
    top = destination(root, set(files))
    actual = {p.relative_to(top).as_posix() for p in top.rglob('*') if p.is_file() and not user_log(p.relative_to(top).as_posix())}
    require(actual == set(files), 'delivery file set mismatch')
    for name, expected in files.items():
        require((top / name).read_bytes() == expected, 'delivery bytes mismatch: ' + name)
    print('FIRMWARE_FOLDER_CHECK_PASS', version, 'OTA=3 STLink=6')
    return version


def publish(root):
    root = checked_root(root)
    # 全源/分区/向量/HEX检查必须通过后才发布，不为旧包伪造新清单。
    check_release(root)
    files, _ = plan(root); files['SHA256.json'] = encoded(hashes(files))
    top = destination(root, set(files))
    for name, data in files.items():
        path = top / name; guard(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        guard(path); path.write_bytes(data)
    return verify_delivery(root)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).parents[1])
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    try: (verify_delivery if args.check else publish)(args.root)
    except (ValueError, OSError, KeyError, AssertionError) as exc:
        parser.exit(1, 'FIRMWARE_FOLDER_FAIL: ' + str(exc) + '\n')
