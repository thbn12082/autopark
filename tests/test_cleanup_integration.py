"""Offline checks for retained download tooling and sensor-layout documentation."""
import hashlib
import importlib.util
import json
from pathlib import Path
import runpy
import sys
from types import ModuleType, SimpleNamespace
import zipfile
import pytest

ROOT=Path(__file__).resolve().parents[1]


@pytest.fixture
def downloader(monkeypatch):
    def no_network(*args, **kwargs):
        raise AssertionError("Offline cleanup tests cannot download")

    # Verification/resume tests need no HTTP implementation. Exercise these paths
    # even in the lightweight UI environment without the optional dataset extras.
    try:
        import requests
    except ImportError:
        requests = ModuleType("requests")
        requests.get = no_network
        monkeypatch.setitem(sys.modules, "requests", requests)
    spec=importlib.util.spec_from_file_location("cleanup_download_full",ROOT/"datasets/download_full.py")
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    monkeypatch.setattr(module.requests,"get",no_network)
    return module


def archive_job(path):
    with zipfile.ZipFile(path,"w") as archive:archive.writestr("sample.txt",b"sample")
    raw=path.read_bytes()
    return dict(name="dataset.zip",url="https://example.invalid/dataset.zip",
                size=len(raw),md5=hashlib.md5(raw).hexdigest())


def test_valid_partial_is_verified_before_publish_and_gets_crc_sidecar(downloader,tmp_path):
    part=tmp_path/"dataset.zip.part";final=tmp_path/"dataset.zip";job=archive_job(part)
    report=downloader.verify(job,part,destination=final)
    assert not part.exists() and final.exists()
    assert report["zip_crc_ok"] is True and report["entries"]==1
    assert report["sha256"]==hashlib.sha256(final.read_bytes()).hexdigest()
    assert json.loads(final.with_suffix(".zip.json").read_text())==report


@pytest.mark.parametrize("damage",["md5","size","zip"])
def test_invalid_partial_never_becomes_a_final_archive(downloader,tmp_path,damage):
    part=tmp_path/"dataset.zip.part";final=tmp_path/"dataset.zip";job=archive_job(part)
    if damage=="md5":job["md5"]="0"*32
    elif damage=="size":job["size"]+=1
    else:
        part.write_bytes(b"not a zip");job.update(size=part.stat().st_size,md5=hashlib.md5(part.read_bytes()).hexdigest())
    with pytest.raises((ValueError,zipfile.BadZipFile)):downloader.verify(job,part,destination=final)
    assert part.exists() and not final.exists() and not final.with_suffix(".zip.json").exists()


def test_resume_branch_cannot_publish_before_checksum_validation(downloader,tmp_path,monkeypatch):
    monkeypatch.setattr(downloader,"ROOT",tmp_path)
    monkeypatch.setattr(downloader.shutil,"disk_usage",lambda _:SimpleNamespace(free=20*1024**3))
    out=tmp_path/"raw/full";out.mkdir(parents=True)
    part=out/"dataset.zip.part";job=archive_job(part);job["md5"]="0"*32
    jobs=tmp_path/"jobs.json";jobs.write_text(json.dumps([job]))
    (out/"dataset.zip.progress.json").write_text(json.dumps({**job,"downloaded_bytes":job["size"],"completed":[]}))
    monkeypatch.setattr(sys,"argv",["download_full.py",str(jobs)])
    with pytest.raises(ValueError,match="MD5"):downloader.main()
    assert part.exists() and not (out/"dataset.zip").exists()


def test_layout_labels_follow_current_channel_mapping(tmp_path,monkeypatch):
    target=tmp_path/"layout.svg"
    monkeypatch.setattr(sys,"argv",["ve_bo_tri_cam_bien.py",str(target)])
    runpy.run_path(str(ROOT/"docs/hardware/ve_bo_tri_cam_bien.py"),run_name="__main__")
    svg=target.read_text(encoding="utf-8")
    assert "VL53L1X #4" in svg and "VL53L1X #3" in svg
    assert "VL53L1X #1 – góc đuôi trái" in svg
    assert "VL53L1X #2 – góc đuôi phải" in svg
