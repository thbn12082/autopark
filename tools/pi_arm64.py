"""Dựng gói Pi 4 bằng Zig trên Linux. Không mở mạng khi đóng gói.

Thư mục headers chứa Python.h của CPython ARM64. Thư mục vendor
chứa các wheel ARM64 đã bung, có cả giấy phép và metadata.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from importlib.metadata import distributions
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

from pi_build import ROOT, bundle, inputs

ABI = "cpython-313-aarch64-linux-gnu"
BINARY = ROOT / "build" / "AutoPark-Pi-arm64.zip"
RUNTIME = {"numpy", "shapely", "opencv-python-headless", "pyserial", "pytest"}


def check_arm64(path):
    with path.open("rb") as stream:
        header = stream.read(20)
    if header.startswith(b"\x7fELF") and (
            header[4:6] != b"\x02\x01" or int.from_bytes(header[18:20], "little") != 183):
        raise ValueError(f"Sai kiến trúc ELF: {path.name}")
    if path.name.endswith(".so") and not header.startswith(b"\x7fELF"):
        raise ValueError(f"Thiếu thông tin ELF: {path.name}")


def verified_payload(path):
    """Từ chối chuyển bản đã cũ hoặc bị sửa sau khi đóng gói."""
    with zipfile.ZipFile(path) as archive:
        meta = json.loads(archive.read("arm64.json"))
        if meta["abi"] != ABI:
            raise ValueError("Gói khác ABI ARM64")
        source = {name.as_posix():sha256((ROOT/name).read_bytes()).hexdigest() for name in inputs()}
        if source != json.loads(archive.read("manifest.json")):
            raise ValueError("Mã nguồn đã thay đổi, cần dựng lại gói ARM64")
        if not source.keys() <= meta["hashes"].keys():
            raise ValueError("Thiếu tệp nguồn trong gói ARM64")
        if set(archive.namelist()) != set(meta["hashes"]) | {"arm64.json"}:
            raise ValueError("Danh mục gói ARM64 không khớp")
        for name, digest in meta["hashes"].items():
            if sha256(archive.read(name)).hexdigest() != digest or source.get(name,digest) != digest:
                raise ValueError(f"Nội dung gói không khớp: {name}")
    return path.read_bytes()


def compile_native(app, headers, jobs):
    import pybind11
    if not (headers/"Python.h").is_file() or not (headers/"pyconfig.h").is_file():
        raise ValueError("Cần bộ header của CPython")
    # Dùng cùng chỉ thị Cython như khi biên dịch trực tiếp trên Pi.
    env = dict(os.environ, AUTOPARK_NATIVE="1")
    subprocess.run([sys.executable, "setup.py", "--name"], cwd=app, env=env, check=True)
    sources = sorted([*(app/"build/cpp/autopark").glob("*/*.cpp"),
                      *(app/"autopark").glob("*/_*native.c")], key=lambda p:-p.stat().st_size)
    bindings = json.loads((app/"native/bindings/sources.json").read_text(encoding="utf8"))
    targets = [(src.parent.name, src.stem, [src]) for src in sources]
    targets.extend((group, "_kernels", [app/name for name in files])
                   for group, files in bindings.items())
    if len(targets) != 27:
        raise ValueError("Không tìm thấy đủ mô-đun C và C++")

    def compile_one(target):
        group, name, files = target
        cpp = files[0].suffix == ".cpp"
        dest = app/"autopark"/group/(name+"."+ABI+".so")
        cmd = [sys.executable, "-m", "ziglang", "c++" if cpp else "cc",
               "-target", "aarch64-linux-gnu.2.31", "-mcpu=cortex_a72",
               "-I"+str(headers), "-DNDEBUG", "-fPIC", "-shared", "-O2", "-g0",
               "-I"+str(app/"native"), "-I"+pybind11.get_include(),
               "-ffp-contract=off", *map(str,files), "-o", str(dest)]
        if cpp:
            cmd.append("-std=c++17")
        subprocess.run(cmd, cwd=app, check=True)
        check_arm64(dest)
        return dest

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        return list(pool.map(compile_one, targets))


def pack(out, headers, vendor, jobs):
    versions = {pkg.name.lower():pkg.version for pkg in distributions(path=[str(vendor)])}
    missing = RUNTIME - set(versions)
    if missing:
        raise ValueError(f"Thiếu thư viện cho Pi: {sorted(missing)}")
    out.parent.mkdir(parents=True, exist_ok=True)
    stage = out.with_suffix(".partial")
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        app = work/"app"
        bundle(work/"source.zip")
        with zipfile.ZipFile(work/"source.zip") as z:
            z.extractall(app)
        native = compile_native(app, headers.resolve(), jobs)
        hashes = {}
        with zipfile.ZipFile(stage, "w", zipfile.ZIP_DEFLATED, compresslevel=5) as archive:
            def add(path, name):
                data = path.read_bytes()
                hashes[name] = sha256(data).hexdigest()
                archive.writestr(name, data)
            for name in [*inputs(), Path("manifest.json")]:
                add(app/name, name.as_posix())
            for file in native:
                add(file, file.relative_to(app).as_posix())
            for path in sorted(vendor.rglob("*")):
                rel = path.relative_to(vendor)
                if not path.is_file() or rel.parts[0] in ("bin",".lock") or "__pycache__" in rel.parts:
                    continue
                if path.is_symlink():
                    raise ValueError(f"Không đóng gói liên kết {path}")
                check_arm64(path)
                add(path, "vendor/"+rel.as_posix())
            archive.writestr("arm64.json", json.dumps(dict(abi=ABI, packages=versions, hashes=hashes)))
    digest = sha256(verified_payload(stage)).hexdigest()
    stage.replace(out)
    print(out, digest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--headers", required=True, type=Path)
    parser.add_argument("--vendor", required=True, type=Path)
    parser.add_argument("--out", type=Path, default=BINARY)
    parser.add_argument("--jobs", type=int, default=3)
    args = parser.parse_args()
    pack(args.out, args.headers, args.vendor, args.jobs)
