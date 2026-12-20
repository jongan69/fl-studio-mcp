import errno

import pytest

from fl_studio_mcp.tools import media_publish as m


def unsupported(*_):
    raise OSError(errno.ENOTSUP, "external filesystem")


def test_file_can_be_published_without_hardlinks_and_never_clobbers(tmp_path, monkeypatch):
    a, b = tmp_path / "staged.wav", tmp_path / "output.wav"
    a.write_bytes(b"verified-audio")
    monkeypatch.setattr(m.os, "link", unsupported)
    m.publish_media_file(a, b)
    assert b.read_bytes() == a.read_bytes()
    a.write_bytes(b"changed")
    with pytest.raises(FileExistsError):
        m.publish_media_file(a, b)
    assert b.read_bytes() == b"verified-audio"


def test_bundle_receipt_is_published_last(tmp_path, monkeypatch):
    a, b = tmp_path / "stage", tmp_path / "output"
    a.mkdir()
    for f in ("manifest.json", "bass.wav", "drums.wav"):
        (a / f).write_text("test", encoding="utf-8")
    copies = []
    orig = m._copy_exclusively

    def record(src, dest):
        copies.append(src.name)
        orig(src, dest)

    monkeypatch.setattr(m, "_copy_exclusively", record)
    m.publish_media_bundle(a, b, "manifest.json", unsupported)
    assert copies == ["bass.wav", "drums.wav", "manifest.json"]
    with pytest.raises(FileExistsError):
        m.publish_media_bundle(a, b, "manifest.json", unsupported)


def test_incomplete_bundle_never_gets_a_receipt(tmp_path, monkeypatch):
    a, b = tmp_path / "stage", tmp_path / "output"
    a.mkdir()
    (a / "123.wav").write_text("asset", encoding="utf-8")
    (a / "receipt.json").write_text("{}", encoding="utf-8")

    def fail(*args, **kwargs):
        raise OSError(errno.ENOSPC, "disk full")

    monkeypatch.setattr(m.shutil, "copyfileobj", fail)
    with pytest.raises(OSError, match="disk full"):
        m.publish_media_bundle(a, b, "receipt.json", unsupported)
    assert b.is_dir() and not (b / "receipt.json").exists() and not (b / "123.wav").exists()


def test_permission_error_does_not_use_copy_fallback(tmp_path, monkeypatch):
    a, b = tmp_path / "stage.wav", tmp_path / "output.wav"
    a.touch()

    def denied(*args):
        raise PermissionError(errno.EACCES, "policy denied")

    monkeypatch.setattr(m.os, "link", denied)
    with pytest.raises(PermissionError):
        m.publish_media_file(a, b)
    assert not b.exists()


def test_masks_only_valid_appledouble_metadata_for_a_staged_peer(tmp_path, monkeypatch):
    monkeypatch.setattr(m.sys, "platform", "darwin")
    good = tmp_path / "bass.wav"
    metadata = tmp_path / "._bass.wav"
    unpaired = tmp_path / "._unrelated"
    for p in (good, metadata, unpaired):
        p.write_bytes(b"\0\5\x16\7")
    assert m.staged_media_files(tmp_path) == {good, unpaired}
    metadata.write_bytes(b"not-appledouble")
    assert m.staged_media_files(tmp_path) == {good, metadata, unpaired}
