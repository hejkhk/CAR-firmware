"""Check the web migration specification against the actual PC baseline.

Read-only; no serial/GUI/hardware operation. All guards survive python -OO.
"""
import argparse
import ast
import hashlib
import json
import re
import struct
from pathlib import Path
from urllib.parse import unquote


class CheckError(RuntimeError):
    pass


def require(condition, message):
    if not condition:
        raise CheckError(message)


def literal(root, file, name):
    tree = ast.parse((root / file).read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == name for target in node.targets
        ):
            return ast.literal_eval(node.value)
    raise CheckError("missing production constant: " + name)


SOURCE_EXCLUDES = {'__pycache__', '.venv', 'venv', 'env', 'node_modules', '.git', 'build', 'dist'}

def source_fingerprints(root):
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted((root / 'PC').rglob('*.py'))
            if not any(part in SOURCE_EXCLUDES for part in p.relative_to(root / 'PC').parts)}

def check(root):
    audit = root / "docs/audit/20261011-web-handoff"
    current = audit / 'SOURCE_INVENTORY_CURRENT.json'
    inventory = json.loads((current if current.exists() else audit / 'SOURCE_INVENTORY.json').read_text(encoding='utf-8'))
    source = source_fingerprints(root)
    require(source == inventory["source_sha256"], "PC source set/hash drift")
    text = (root / "docs/网页上位机制作交接.md").read_text(encoding="utf-8")
    headings = re.findall(r"^## (\d+)\.", text, re.M)
    require(headings == [str(n) for n in range(1, 17)], "16 chapter order mismatch")
    require(text.count("```") % 2 == 0, "unclosed code fence")
    body = re.sub(r"```[\s\S]*?```", "", text)
    count = 0
    for url in re.findall(r"\]\(([^)]+)\)", body):
        if re.match(r"^[a-zA-Z]+:", url) or url.startswith("#"):
            continue
        target = (root / "docs" / unquote(url.split("#")[0])).resolve()
        require(target.is_relative_to(root.resolve()), "link escapes repository: " + url)
        require(target.is_file(), "broken local link: " + url)
        count += 1
    for file in ("README.md", "交接文档.md"):
        require("docs/网页上位机制作交接.md" in (root / file).read_text(encoding="utf-8"),
                "missing current entry: " + file)
    require("网页上位机制作实施规格" in (root / "修改.md").read_text(encoding="utf-8"),
            "missing chronological change record")
    for phrase in ("尚未实现", "不是当前Python服务已有功能", "10.219s", "10.220s",
                   "10.225s", "512", "250ms", "boot_id", "十进制字符串",
                   "103-2动作继续锁定", "controller", "ACK不等于成功启动"):
        require(phrase in text, "missing migration boundary: " + phrase)
    names = literal(root, "PC/motor_official_ui.py", "FUNCTION_NAMES")
    lengths = literal(root, "PC/motor_official_ui.py", "RESPONSE_DATA_LENGTHS")
    expected = {f"{k:02X}": {"name": v, "response_data_length": lengths[k]}
                for k, v in names.items()}
    require(expected == inventory["motor_functions"], "motor registry drift")
    for code, value in expected.items():
        require(f'| 0x{code} | {value["name"]} | {value["response_data_length"]} |' in text,
                "motor table mismatch: " + code)
    registers = literal(root, "PC/pc_vqf_module.py", "JY_REGS")
    require(json.loads(json.dumps(registers)) == inventory["jy_registers"], "JY registry drift")
    for reg in registers:
        require(f"| 0x{reg[0]:02X} | {reg[1]} | {reg[2]} |" in text, "JY table mismatch")
    tree = ast.parse((root / "PC/pc_vqf_module.py").read_text(encoding="utf-8"))
    pure = [n for n in tree.body if isinstance(n, ast.FunctionDef)
            and n.name in ("crc16_ccitt", "build_frame")]
    namespace = {"struct": struct, "HEAD": b"\xaa\x55"}
    exec(compile(ast.Module(body=pure, type_ignores=[]), "production_codec", "exec"), namespace)
    vectors = json.loads((audit / "GOLDEN_VECTORS.json").read_text(encoding="utf-8"))
    require(namespace["crc16_ccitt"](b"123456789") == 0x29B1, "CRC reference mismatch")
    require(vectors["crc_test"]["result_hex"] == "29B1", "CRC record mismatch")
    for vector in vectors["vectors"]:
        frame = namespace["build_frame"](vector["cmd"], vector["seq"],
                                          bytes.fromhex(vector["payload_hex"]))
        require(frame.hex(" ").upper() == vector["frame_hex"], "golden frame mismatch")
        require(vector["frame_hex"] in text, "golden vector missing from specification")
    history = (root / "交接文档.md").read_bytes()
    marker = b"# " + "历史审查证据".encode()
    require(marker in history, "history missing")
    suffix = history[history.index(marker):]
    require(hashlib.sha256(suffix).hexdigest() ==
            "26cffcb1af6162243ad7ab6038a5868701afb3b0dd65279fd0293e1e3ff0cffd",
            "historical handoff bytes drift")
    return dict(chapters=16, motor_functions=len(names), jy_registers=len(registers),
                pc_fingerprints=len(source), local_links=count, golden_frames=len(vectors["vectors"]),
                result="WEB HANDOFF CHECK PASS; documentation only; no hardware operation")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[3])
    args = parser.parse_args()
    try:
        print(json.dumps(check(args.root.resolve()), ensure_ascii=False))
    except (CheckError, OSError, ValueError, SyntaxError, KeyError) as exc:
        print("WEB HANDOFF CHECK FAIL:", exc)
        raise SystemExit(1)
