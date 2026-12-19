"""Cài bản dựng riêng qua SSH, kiểm trên chính Pi rồi đổi liên kết. Không mở USB."""
import argparse
from hashlib import sha256
from ipaddress import IPv4Address
from io import BytesIO
import re
import zipfile
import shlex
import subprocess
import sys

from pi_build import bundle, ROOT
from pi_arm64 import BINARY, verified_payload

# Có thể dùng lại bản đã kiểm trên Pi. Không phát lệnh hoặc mở USB.
INSTALL = """
import hashlib, json, os, pathlib, platform, subprocess, sys, sysconfig, tempfile, zipfile
from io import BytesIO
buf = sys.stdin.buffer.read()
staged = len(sys.argv) == 6
if not staged and hashlib.sha256(buf).hexdigest() != sys.argv[1]:
    raise RuntimeError("Gói nguồn không toàn vẹn")
if sys.version_info < (3, 11):
    raise RuntimeError("Cần Python 3.11 trở lên")
base = pathlib.Path.home() / "autopark-pi"
import fcntl
runtime = pathlib.Path("/run/user")/str(os.getuid())
stage_only = sys.argv[3] == "stage"
if runtime.is_dir() and not stage_only:
    lock = (runtime/"autopark-fsd.sock.lock").open("a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise RuntimeError("Phiên FSD đang giữ USB, không đổi bản cài khi xe còn kết nối")
releases = base / "releases"
releases.mkdir(parents=True,exist_ok=True)
if staged:
    release = (releases/sys.argv[4]).resolve(strict=True)
    if release.parent != releases.resolve() or release.name != sys.argv[4]:
        raise RuntimeError("Thư mục bản chờ không hợp lệ")
else:
    release = pathlib.Path(tempfile.mkdtemp(dir=releases, prefix=sys.argv[1][:12]+"-"))
source = release / "source"
app = release / "app"
env = release / "venv"
if staged:
    offline = True
    index = (app/"arm64.json").read_bytes()
    if app.is_symlink() or hashlib.sha256(index).hexdigest() != sys.argv[5]:
        raise RuntimeError("Bản chờ khác gói ARM64 trên laptop")
    for name, digest in json.loads(index)["hashes"].items():
        path = app/name
        if (path.resolve(strict=True) != path or
                hashlib.sha256(path.read_bytes()).hexdigest() != digest):
            raise RuntimeError("Tệp trên Pi đã đổi: "+name)
    print("Đã xác minh bản có sẵn", release.name)
else:
    with zipfile.ZipFile(BytesIO(buf)) as z:
        offline = "arm64.json" in z.namelist()
        if offline:
            meta = json.loads(z.read("arm64.json"))
            if (platform.machine() != "aarch64" or sysconfig.get_config_var("SOABI") != meta["abi"]
                    or platform.libc_ver()[0] != "glibc"
                    or tuple(map(int, platform.libc_ver()[1].split(".")[:2])) < (2, 31)):
                raise RuntimeError("Gói ngoại tuyến cần Linux ARM64, glibc từ 2.31 và CPython 3.13")
        z.extractall(app if offline else source)
del buf

def run(*cmd, cwd=source):
    subprocess.run(cmd,cwd=cwd,check=True)

py = env / "bin/python"
if offline:
    # Không tải gói từ Internet, không phụ thuộc pip hoặc trình biên dịch trên xe.
    libs = env/"lib"/"python3.13"/"site-packages"
    vendor = str(app/"vendor")+chr(10)
    if staged:
        if (libs/"autopark.pth").read_text(encoding="utf8") != vendor:
            raise RuntimeError("Sai thư mục thư viện của bản chờ")
    else:
        run(sys.executable,"-m","venv","--without-pip",env,cwd=release)
        (libs/"autopark.pth").write_text(vendor, encoding="utf-8")
    run(py,"-B","-m","autopark.bootstrap.pi_parking","--check",cwd=app)
else:
    run(sys.executable,"-m","venv",env)
    run(py,"-m","pip","install","--only-binary=:all:","-r","tools/pi-requirements.txt")
    run(py,"-B","tools/pi_build.py","--out",app,"--jobs","1")
if sys.argv[2] == "field":
    run(py,"-B","tools/check_pi.py","tests/test_optimized_c1_pi.py",
        "tests/test_real_imu_c1.py","tests/test_fsd_reverse_release.py",cwd=app)
else:
    run(py,"-B","tools/check_pi.py",cwd=app)
if stage_only:
    print("Đã kiểm bản chờ, chưa chuyển phiên", app)
    sys.exit(0)
current = base/"current"
tmp = release / "active"
tmp.symlink_to(app, target_is_directory=True)
if current.is_symlink():
    print("Bản trước:", current.resolve())
elif current.exists():
    raise RuntimeError("Không ghi đè thư mục current đang có")
tmp.replace(current)
print("Đã chọn bản", app)
"""


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", type=IPv4Address, required=True)
    parser.add_argument("--offline", action="store_true", help="dùng gói ARM64 có sẵn thư viện")
    parser.add_argument("--field-only", action="store_true", help="Chỉ kiểm trên dữ liệu xe đã ghi, không dùng bo giả")
    parser.add_argument("--stage-only", action="store_true",
                        help="Dựng và kiểm bản chờ, không thay phiên đang giữ USB")
    parser.add_argument("--staged", metavar="RELEASE",
                        help="Xác minh lại gói ARM64 đã có trên Pi, không truyền lại tệp")
    args = parser.parse_args()
    if args.staged is not None and not re.fullmatch(r"[0-9a-f]{12}-[a-zA-Z0-9_-]{8}", args.staged):
        parser.error("Tên thư mục bản chờ không hợp lệ")
    if args.offline or args.staged:
        data = verified_payload(BINARY)
    else:
        path = ROOT/"build"/"AutoPark-Pi.zip"
        bundle(path)
        data = path.read_bytes()
    digest = sha256(data).hexdigest()
    cmd = ["ssh", "-T", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5",
           "-o", "StrictHostKeyChecking=yes", "-o", "HostKeyAlias=10.12.194.1",
           "xe@"+str(args.host), "python3 -c "+shlex.quote(INSTALL)+" "+digest+(" field" if args.field_only else " full")+(" stage" if args.stage_only else " activate")]
    if args.staged:
        if not args.staged.startswith(digest[:12]+"-"):
            parser.error("Tên bản chờ không trùng gói đang có trên laptop")
        with zipfile.ZipFile(BytesIO(data)) as archive:
            expected = sha256(archive.read("arm64.json")).hexdigest()
        cmd[-1] += " "+shlex.quote(args.staged)+" "+expected
        data = b""
    return subprocess.run(cmd, input=data).returncode


if __name__ == "__main__":
    sys.exit(main())
