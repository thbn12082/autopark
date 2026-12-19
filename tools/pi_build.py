"""Tạo gói mã nguồn cho Pi hoặc bản dựng độc lập. Không mở thiết bị."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def inputs():
    for name in ("setup.py", "pyproject.toml", "tools/pi_build.py", "tools/check_pi.py",
                 "tests/test_cpp_parking.py", "tests/test_pi_controller.py", "tests/test_pi_kernels.py",
                 "tests/test_fixed_map_legs.py", "tests/test_fsd_c1_drive.py", "tests/test_throttle_steps.py",
                 "tests/test_c1_combined_arcs.py", "tests/test_c1_direction_interlock.py",
                 "tests/test_fsd_forward_cusp.py", "tests/test_cruise_real_loss.py",
                 "tests/test_pi_turn_drive.py", "tests/test_pi_wall_kernel.py", "tests/test_c1_launch_lag.py",
                 "tests/test_optimized_c1_pi.py", "tests/test_real_imu_c1.py",
                 "tests/test_fsd_reverse_release.py", "tests/data/c1_drive_20261218.json",
                 "tests/data/rail2_imu_c1.npz", "tests/data/c1_drive_20261219.json", "tools/pi-requirements.txt"):
        yield Path(name)
    for base in ("autopark", "configs", "scenarios", "native"):
        for filename in sorted((ROOT/base).rglob("*")):
            if filename.is_file() and (filename.suffix in (".py", ".c", ".cpp", ".h", ".hpp", ".json", ".svg")
                                       or filename.name == "CMakeLists.txt" or filename == ROOT/"native/README.md"):
                yield filename.relative_to(ROOT)
    for name in ("c1_mount", "dv1_c1", "c1_sign", "c1_restart", "imu_z"):
        yield Path("docs/measurements") / f"{name}_20261213.json"


def bundle(target):
    files = list(inputs())
    manifest = {}
    target.parent.mkdir(parents=True, exist_ok=True)
    stage = target.with_suffix(".partial")
    with zipfile.ZipFile(stage, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in files:
            data = (ROOT/name).read_bytes()
            archive.writestr(name.as_posix(), data)
            manifest[name.as_posix()] = sha256(data).hexdigest()
        archive.writestr("manifest.json", json.dumps(manifest, indent=2))
    stage.replace(target)
    print(target, sha256(target.read_bytes()).hexdigest())


def compile_core(target, jobs):
    if target.resolve() == ROOT or ROOT.is_relative_to(target.resolve()):
        raise ValueError("Cần thư mục dựng độc lập")
    target.mkdir(parents=True, exist_ok=True)
    manifest = ROOT/"manifest.json"
    if manifest.is_file():
        expected = json.loads(manifest.read_text(encoding="utf8"))
        for name in inputs():
            if expected.get(name.as_posix()) != sha256((ROOT/name).read_bytes()).hexdigest():
                raise RuntimeError(f"Sai mã kiểm tệp {name}")
    env = dict(os.environ, AUTOPARK_NATIVE="1")
    build = ROOT/"build"/"pi-obj"
    subprocess.run([sys.executable, "-B", "setup.py", "build_py", "--build-lib", str(target),
                    "build_ext", "--build-lib", str(target), "--build-temp", str(build),
                    "--parallel", str(jobs)], env=env, cwd=ROOT, check=True)
    for rel in inputs():
        if rel.parts[0] != "autopark":
            (target/rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT/rel, target/rel)
    subprocess.run([sys.executable,"-B","-m","autopark.bootstrap.pi_parking","--check"],
                   cwd=target, check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--bundle", type=Path)
    parser.add_argument("--out", type=Path, default=ROOT/"build"/"pi-core")
    parser.add_argument("--jobs", type=int, default=2)
    args = parser.parse_args()
    if args.bundle:
        bundle(args.bundle)
    else:
        compile_core(args.out.resolve(), args.jobs)
