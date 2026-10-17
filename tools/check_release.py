"""Verify exact source snapshot, release addresses, metadata, vectors and versions."""
from pathlib import Path
import hashlib
import json
import struct
import sys

def require(condition, message):
    # 发布校验在 -O/-OO 下也必须执行，不能使用会被移除的 assert。
    if not condition:
        raise AssertionError(message)


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'F407Project/Bootloader'))
from release_inputs import source_inputs


def hex_bytes(path):
    data, upper, ended = {}, 0, False
    for line in path.read_text().splitlines():
        require(not ended and line.startswith(':'), 'HEX record after EOF or missing colon')
        rec = bytes.fromhex(line[1:])
        require(len(rec) >= 5 and len(rec) == rec[0]+5 and sum(rec) % 256 == 0, 'HEX checksum/length')
        n, addr, kind, payload = rec[0], int.from_bytes(rec[1:3], 'big'), rec[3], rec[4:-1]
        if kind == 4:
            require(n == 2 and addr == 0, 'HEX upper address record')
            upper = int.from_bytes(payload, 'big') << 16
        elif kind == 0:
            require(n and addr+n <= 0x10000, 'HEX data address rollover')
            for off, b in enumerate(payload):
                absolute = upper+addr+off
                require(absolute not in data, 'HEX overlapping address')
                data[absolute] = b
        elif kind == 1:
            require(n == 0 and addr == 0, 'HEX EOF record')
            ended = True
        else:
            raise AssertionError('Unexpected HEX record')
    require(ended and data, 'HEX missing EOF or empty image')
    return data


def vector_check(image, base, ram_end, end):
    require(len(image) >= 8, 'Missing vector table')
    sp, pc = struct.unpack_from('<II', image)
    require(0x20000000 < sp <= ram_end and not sp & 7, 'Stack vector out of RAM/alignment')
    require(pc & 1 and base < pc < end, 'Reset vector outside image/Thumb')
    return sp, pc


def check_release(root=ROOT):
    root = Path(root).resolve()
    dist = root / 'F407Project/Bootloader/release'
    manifest = json.loads((dist/'SHA256.json').read_text(encoding='utf-8'))
    names = ['F407', 'F103_IMU', 'F103_ARM']
    expected = {name+suffix for name in names for suffix in ('_BOOT.hex', '_FIRST_INSTALL.hex', '_OTA.bin')}
    require(set(manifest) == expected, 'Release artifact set differs')
    require({p.name for p in dist.iterdir() if p.suffix in ('.hex', '.bin')} == expected, 'Unlisted artifact')
    for name, row in manifest.items():
        data = (dist/name).read_bytes()
        require(len(data) == row['size'] and hashlib.sha256(data).hexdigest() == row['sha256'], name)
    build = json.loads((dist/'BUILD_MANIFEST.json').read_text(encoding='utf-8'))
    require(build['artifacts'] == manifest and build['hardware_validated'] is False, 'Release invariant failed')
    current = source_inputs(root)
    # 集合与字节都必须相同，禁止新文件绕过“完整源码快照”检查。
    require(set(current) == set(build['source_sha256']), 'Source snapshot path set differs')
    require(current == build['source_sha256'], 'Source snapshot bytes differ')
    version = build['package_version']
    require(type(version) is int and 0 <= version <= 0xFFFFFFFF, 'Invalid package version')
    for node, name in enumerate(names):
        image = (dist/(name+'_OTA.bin')).read_bytes()
        base = 0x08020000 if node == 0 else 0x08002000
        limit = 0x20000 if node == 0 else 0xDC00
        ram_end = 0x20020000 if node == 0 else 0x20005000
        require(24 <= len(image) <= limit, 'Application image size')
        sp, pc = vector_check(image, base, ram_end, base+len(image)-16)
        tail = struct.unpack_from('<4I', image, len(image)-16)
        require(tail == (0x3241544F, node, base, version), 'OTA target/base/package version mismatch: '+name)
        boot = hex_bytes(dist/(name+'_BOOT.hex'))
        first = hex_bytes(dist/(name+'_FIRST_INSTALL.hex'))
        boot_end = max(boot)+1
        boot_limit = 0x08008000 if node == 0 else 0x08002000
        # BOOT由连续二进制生成；范围必须精确连续，不允许空洞或分离的额外记录。
        require(0x08000008 <= boot_end <= boot_limit, 'BOOT address range')
        require(set(boot) == set(range(0x08000000, boot_end)), 'BOOT address hole/extra record')
        boot_image = bytes(boot[a] for a in range(0x08000000, boot_end))
        vector_check(boot_image, 0x08000000, ram_end, boot_end)
        metadata = set(range(0x08008000, 0x08010000)) if node == 0 else set()
        allowed = set(boot) | set(range(base, base+len(image))) | metadata
        # FIRST_INSTALL负责清除F407两个元数据扇区；完整32768字节必须全FF。
        require(set(first) == allowed, 'FIRST_INSTALL missing/extra addresses: '+name)
        require(all(first[a] == 0xFF for a in metadata), 'F407 metadata must be erased (FF)')
        require(all(first[a] == b for a, b in boot.items()), 'FIRST_INSTALL boot differs')
        require(bytes(first[a] for a in range(base, base+len(image))) == image, 'FIRST_INSTALL app differs')
        print(name, 'VERSION', version, 'APP_BYTES', len(image), 'VECTOR', hex(sp), hex(pc), 'HEX PASS')
    print('RELEASE CHECK PASS: 9 artifacts, exact source snapshot, exact HEX ranges/FF metadata, boot/app vectors, package-matched tails')


if __name__ == '__main__':
    check_release()
