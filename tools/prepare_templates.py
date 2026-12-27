"""Copy three verified runtime data files from the local RAW Bridge release.

No network access. The executable is read as an archive and never launched.
"""
import argparse
import hashlib
from pathlib import Path

from PyInstaller.archive.readers import CArchiveReader

from rawbridge import ASSETS


RELEASE = "8240aa171ffbdb02225ac618e3718eb65fdc3ec0d54e2edcde45930921516de6"
TEMPLATES = {
    "layout.bin": "510b566909ef3262fc98570709c051886c55d78912d41acf96528b1aab4c632a",
    "x1d.bin": "857006b8324ad3d6e5f24afde5850a3dd2e167db4e85fa0b9c7d428bbb7f89d3",
    "x2dii.bin": "b3530cff5ef2e6486e34585176435dc7dca876c91b375fc19708317880da46a4",
}


def prepare(exe, output=ASSETS):
    if exe.stat().st_size != 44749920 or hashlib.sha256(exe.read_bytes()).hexdigest() != RELEASE:
        raise ValueError("Expected the unmodified Windows x64 v3.2-beta release. See docs/BUILD.md.")
    archive = CArchiveReader(str(exe))
    pending = {}
    for name, expected in TEMPLATES.items():
        data = archive.extract(name)
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError(f"Template checksum failed for {name}")
        path = output / name
        if path.exists():
            if path.read_bytes() != data:
                raise ValueError(f"Refusing to overwrite a different file at {path}")
        else:
            pending[path] = data
    for path, data in pending.items():
        with path.open("xb") as stream:
            stream.write(data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("exe", type=Path, help="Local RAW-Bridge-v3.2-beta-Windows-x64.exe")
    args = parser.parse_args()
    try:
        prepare(args.exe)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print("Verified all three camera templates in assets/.")
