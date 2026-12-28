"""Packs widget/7hills into an .icuewidget file: a plain zip with the widget's files at the top.

    python widget/pack.py dist/7HillsLink.icuewidget

The same files give the same package, byte for byte, so anybody can check the one in a release.
"""
import json
import re
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).parent / "7hills"


def pack(out: Path) -> str:
    version = json.loads((HERE / "manifest.json").read_text(encoding="utf-8"))["version"]
    shown = re.search(r"const VERSION = '([\d.]+)'", (HERE / "scripts" / "main.js").read_text(encoding="utf-8")).group(1)
    if shown != version:
        raise SystemExit(f"manifest.json says {version}, main.js says {shown}")
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as z:
        for f in sorted(HERE.rglob("*"), key=lambda p: p.relative_to(HERE).as_posix()):
            if f.is_file():
                info = zipfile.ZipInfo(f.relative_to(HERE).as_posix(), (2026, 1, 1, 0, 0, 0))
                info.create_system, info.external_attr = 3, 0o644 << 16
                data = f.read_bytes()
                # A checkout on Windows may have turned the line ends.
                z.writestr(info, data if f.suffix in (".png", ".woff2") else data.replace(b"\r\n", b"\n"))
    return version


if __name__ == "__main__":
    print("widget", pack(Path(sys.argv[1])))
