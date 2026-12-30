from __future__ import annotations

import os

import pytest

from app.core.download_engine import DownloadEngine, local_target
from app.core.drive_client import DriveClient
from app.core.folder_scanner import FolderScanner
from app.core.job_control import JobControl
from app.core.public_link_resolver import parse_drive_url, resolve_link
from app.core.transfer_engine import DriveCopyEngine
from app.core.upload_engine import UploadEngine, scan_local
from app.database.models import (
    COMPLETED,
    FAILED,
    KIND_DOWNLOAD,
    KIND_DRIVE_COPY,
    KIND_UPLOAD,
    PAUSED,
    NewItem,
)
from app.utils.errors import (
    DownloadRestrictedError,
    InvalidLinkError,
    NotFoundError,
    UnsupportedLinkError,
)
from app.utils.format import safe_filename

ID = "1AbCdEfGhIjKlMnOpQrStUvWxYz012345"


# ---------------------------------------------------------------- URL parsing
@pytest.mark.parametrize(
    "url,kind,key",
    [
        (f"https://drive.google.com/file/d/{ID}/view?usp=sharing", "file", ""),
        (f"https://drive.google.com/open?id={ID}", "unknown", ""),
        (f"https://drive.google.com/drive/folders/{ID}?usp=sharing", "folder", ""),
        (f"https://drive.google.com/drive/u/1/folders/{ID}", "folder", ""),
        (f"https://drive.google.com/drive/folders/{ID}?resourcekey=0-abc_DEF", "folder", "0-abc_DEF"),
        (f"https://drive.google.com/folderview?id={ID}", "folder", ""),
        (f"https://docs.google.com/document/d/{ID}/edit", "file", ""),
        (f"drive.google.com/file/d/{ID}/view", "file", ""),
        (ID, "unknown", ""),
    ],
)
def test_parse_valid(url, kind, key):
    link = parse_drive_url(url)
    assert link.id == ID and link.kind == kind and link.resource_key == key


@pytest.mark.parametrize("text", ["", "   ", "hello world", "ftp://x", "not a url at all!"])
def test_parse_invalid(text):
    with pytest.raises(InvalidLinkError):
        parse_drive_url(text)


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/file/d/" + ID,
        "https://drive.google.com/drive/my-drive",
        "https://drive.google.com/drive/shared-with-me",
        f"https://docs.google.com/document/d/e/2PACX-{ID}/pub",
        "https://drive.google.com/",
    ],
)
def test_parse_unsupported(url):
    with pytest.raises(UnsupportedLinkError):
        parse_drive_url(url)


def test_safe_filename_and_traversal(tmp_path):
    assert safe_filename("a:b*c?.txt") == "a_b_c_.txt"
    assert safe_filename("..") == "_"
    assert safe_filename("CON.txt").startswith("_")
    t = local_target(tmp_path, "../../evil/../x.txt")
    assert tmp_path.resolve() in t.resolve().parents


# ---------------------------------------------------------------- resolver / scanner
def build_tree(drive):
    drive.folder("F1", "Shared", "root")
    drive.folder("F2", "Sub", "F1")
    drive.folder("F3", "Deep", "F2")
    drive.file("a", "a.txt", "F1", b"alpha")
    drive.file("b", "b.bin", "F2", os.urandom(700_000))
    drive.file("c", "c.txt", "F3", b"gamma")
    drive.file("d", "empty.txt", "F3", b"")


def test_resolve_file_and_folder(client, drive):
    build_tree(drive)
    drive.folder("F1xxxxxxxxxx", "Shared2", "root")
    r = resolve_link(client, parse_drive_url("https://drive.google.com/drive/folders/F1xxxxxxxxxx"))
    assert r.is_folder and r.name == "Shared2"


def test_resolve_errors(client, drive):
    with pytest.raises(NotFoundError):
        resolve_link(client, parse_drive_url("https://drive.google.com/file/d/" + ID))
    drive.file(ID, "locked.bin", "root", b"x" * 10)
    drive.files[ID]["capabilities"] = {"canDownload": False, "canCopy": False}
    with pytest.raises(DownloadRestrictedError):
        resolve_link(client, parse_drive_url("https://drive.google.com/file/d/" + ID))


def test_resource_key_required(client, drive):
    drive.file(ID, "k.bin", "root", b"123")
    drive.require_key[ID] = "0-KEY"
    with pytest.raises(NotFoundError):
        resolve_link(client, parse_drive_url(f"https://drive.google.com/file/d/{ID}/view"))
    r = resolve_link(client, parse_drive_url(f"https://drive.google.com/file/d/{ID}/view?resourcekey=0-KEY"))
    assert r.name == "k.bin"


def test_scan_nested_and_paging(client, drive):
    drive.folder("ROOTFOLDER1", "Big", "root")
    for i in range(2500):  # forces pagination (page size 1000)
        drive.file(f"f{i}", f"file{i}.txt", "ROOTFOLDER1", b"x")
    drive.folder("SUBFOLDER11", "Sub", "ROOTFOLDER1")
    drive.file("deepfile11", "deep.txt", "SUBFOLDER11", b"hello")
    res = resolve_link(client, parse_drive_url("https://drive.google.com/drive/folders/ROOTFOLDER1"))
    seen: list[tuple[int, int]] = []
    scan = FolderScanner(client).scan(res, on_progress=lambda f, d: seen.append((f, d)))
    assert len(scan.files) == 2501 and len(scan.folders) == 2
    assert scan.total_bytes == 2500 + 5
    paths = {e.rel_path for e in scan.entries}
    assert "Big/Sub/deep.txt" in paths and "Big" in paths
    assert seen[-1] == (2501, 1)
    first_idx = {e.rel_path: i for i, e in enumerate(scan.entries)}
    assert first_idx["Big/Sub"] < first_idx["Big/Sub/deep.txt"]


def test_scan_flags_restricted(client, drive):
    drive.folder("RFxxxxxxxx", "R2", "root")
    drive.file("ok2xxxxxxx", "ok.txt", "RFxxxxxxxx", b"1")
    drive.file("bad2xxxxxx", "bad.txt", "RFxxxxxxxx", b"2")
    drive.files["bad2xxxxxx"]["capabilities"] = {"canDownload": False, "canCopy": False}
    res = resolve_link(client, parse_drive_url("https://drive.google.com/drive/folders/RFxxxxxxxx"))
    scan = FolderScanner(client).scan(res)
    assert [e.name for e in scan.skipped] == ["bad.txt"]


# ---------------------------------------------------------------- client retry / errors
def test_retry_on_rate_limit_then_success(client, drive):
    drive.file("abcdefghij", "x.txt", "root", b"1")
    drive.fail_queue += [("abcdefghij", 429, ""), ("abcdefghij", 503, "")]
    assert client.get_file("abcdefghij")["name"] == "x.txt"


def test_retry_exhausted_raises(drive):
    c = DriveClient(drive, max_retries=2, backoff_base=0.0, sleep=lambda s: None)
    drive.file("abcdefghij", "x.txt", "root", b"1")
    drive.fail_queue += [("abcdefghij", 500, "")] * 5
    from app.utils.errors import ServerError

    with pytest.raises(ServerError):
        c.get_file("abcdefghij")


def test_quota_not_retried(client, drive):
    from app.utils.errors import QuotaExceededError

    drive.storage_full = True
    with pytest.raises(QuotaExceededError):
        client.start_upload_session("a", "root", 1, "text/plain")


def test_resumable_upload_resume_and_query(client, drive):
    data = os.urandom(900_000)
    parent = "root"
    uri = client.start_upload_session("big.bin", parent, len(data), "application/octet-stream")
    sess = drive.sessions[uri.rsplit("/", 1)[1]]
    # first chunk manually, then resume from the saved URI
    client.chunk_size = 256 * 1024
    from fake_drive import FakeResponse  # noqa: F401

    client._request(
        "PUT", uri, data=data[:262144], headers={"Content-Range": f"bytes 0-262143/{len(data)}"}, ok=(308,)
    )
    assert len(sess["data"]) == 262144
    res = client.upload_resumable(
        name="big.bin",
        parent_id=parent,
        size=len(data),
        mime="application/octet-stream",
        read=lambda o, n: data[o : o + n],
        resume_uri=uri,
    )
    assert drive.data[res["id"]] == data


def test_expired_session_restarts(client, drive):
    data = b"z" * 1000
    res = client.upload_resumable(
        name="s.bin",
        parent_id="root",
        size=1000,
        mime="x/y",
        read=lambda o, n: data[o : o + n],
        resume_uri="https://www.googleapis.com/fake-upload/dead",
    )
    assert drive.data[res["id"]] == data


def test_zero_byte_upload(client, drive):
    res = client.upload_resumable(
        name="z.txt", parent_id="root", size=0, mime="text/plain", read=lambda o, n: b""
    )
    assert drive.files[res["id"]]["name"] == "z.txt"


# ---------------------------------------------------------------- engines
def scan_items(client, link):
    res = resolve_link(client, parse_drive_url(link))
    scan = FolderScanner(client).scan(res)
    return res, [
        NewItem(
            rel_path=e.rel_path,
            name=e.name,
            is_folder=e.is_folder,
            source_id=e.id,
            resource_key=e.resource_key,
            mime=e.mime,
            size=e.size,
            md5=e.md5,
            status="skipped" if e.skip_reason else "pending",
            error=e.skip_reason,
        )
        for e in scan.entries
    ]


def dest_tree(drive, folder_id, prefix=""):
    out = {}
    for f in drive.children(folder_id):
        p = f"{prefix}{f['name']}"
        if f["mimeType"] == "application/vnd.google-apps.folder":
            out[p + "/"] = None
            out.update(dest_tree(drive, f["id"], p + "/"))
        else:
            out[p] = drive.data[f["id"]]
    return out


@pytest.mark.parametrize("mode,method", [("auto", "Server-side copy"), ("stream", "Local streaming")])
def test_drive_copy_preserves_hierarchy(ctx, client, drive, repo, mode, method):
    drive.folder("DEST0000000", "Dest", "root")
    drive.folder("SRCROOT0000", "Shared", "root")
    drive.folder("SRCSUB00000", "Sub", "SRCROOT0000")
    drive.file("s1xxxxxxxx", "a.txt", "SRCROOT0000", b"alpha")
    drive.file("s2xxxxxxxx", "b.bin", "SRCSUB00000", os.urandom(600_000))
    drive.file("s3xxxxxxxx", "empty.txt", "SRCSUB00000", b"")
    res, items = scan_items(client, "https://drive.google.com/drive/folders/SRCROOT0000")
    job_id = repo.create_job(
        kind=KIND_DRIVE_COPY,
        title="Shared",
        items=items,
        account_id=None,
        dest_folder_id="DEST0000000",
        mode=mode,
    )
    status = DriveCopyEngine(ctx).run(job_id, JobControl())
    assert status == COMPLETED
    tree = dest_tree(drive, "DEST0000000")
    assert tree["Shared/"] is None and tree["Shared/Sub/"] is None
    assert tree["Shared/a.txt"] == b"alpha"
    assert tree["Shared/Sub/b.bin"] == drive.data["s2xxxxxxxx"]
    assert tree["Shared/Sub/empty.txt"] == b""
    job = repo.get_job(job_id)
    assert job.done_files == 3 and job.failed_files == 0 and job.done_bytes == 600_005
    assert job.method == method


def test_copy_forbidden_falls_back_to_streaming(ctx, client, drive, repo):
    drive.folder("DEST0000000", "Dest", "root")
    drive.file("s1xxxxxxxx", "a.bin", "root", os.urandom(300_000))
    drive.forbid_copy.add("s1xxxxxxxx")
    res, items = scan_items(client, "https://drive.google.com/file/d/s1xxxxxxxx/view")
    job_id = repo.create_job(kind=KIND_DRIVE_COPY, title="a", items=items, dest_folder_id="DEST0000000")
    assert DriveCopyEngine(ctx).run(job_id, JobControl()) == COMPLETED
    assert repo.get_job(job_id).method == "Local streaming"
    assert dest_tree(drive, "DEST0000000")["a.bin"] == drive.data["s1xxxxxxxx"]


def test_duplicate_detection_and_idempotent_rerun(ctx, client, drive, repo):
    drive.folder("DEST0000000", "Dest", "root")
    drive.file("s1xxxxxxxx", "a.txt", "root", b"hello")
    res, items = scan_items(client, "https://drive.google.com/file/d/s1xxxxxxxx/view")
    for _ in range(2):
        jid = repo.create_job(kind=KIND_DRIVE_COPY, title="a", items=items, dest_folder_id="DEST0000000")
        assert DriveCopyEngine(ctx).run(jid, JobControl()) == COMPLETED
    assert len(drive.children("DEST0000000")) == 1


def test_failure_then_retry_failed(ctx, client, drive, repo):
    drive.folder("DEST0000000", "Dest", "root")
    drive.file("s1xxxxxxxx", "a.txt", "root", b"hello")
    res, items = scan_items(client, "https://drive.google.com/file/d/s1xxxxxxxx/view")
    jid = repo.create_job(
        kind=KIND_DRIVE_COPY, title="a", items=items, dest_folder_id="DEST0000000", mode="server"
    )
    drive.fail_queue += [("/copy", 403, "forbidden")]
    assert DriveCopyEngine(ctx).run(jid, JobControl()) == FAILED
    job = repo.get_job(jid)
    assert job.failed_files == 1 and repo.list_errors()
    assert repo.reset_failed_items(jid) == 1
    assert DriveCopyEngine(ctx).run(jid, JobControl()) == COMPLETED


def test_pause_keeps_state_and_resumes(ctx, client, drive, repo):
    drive.folder("DEST0000000", "Dest", "root")
    drive.file("s1xxxxxxxx", "a.txt", "root", b"hello")
    res, items = scan_items(client, "https://drive.google.com/file/d/s1xxxxxxxx/view")
    jid = repo.create_job(kind=KIND_DRIVE_COPY, title="a", items=items, dest_folder_id="DEST0000000")
    control = JobControl()
    control.pause()
    assert DriveCopyEngine(ctx).run(jid, control) == PAUSED
    assert repo.count_items(jid, "pending") == 1
    assert DriveCopyEngine(ctx).run(jid, JobControl()) == COMPLETED


def test_stream_resumes_upload_session(ctx, client, drive, repo):
    """An interrupted streaming upload continues from the saved session URI."""
    drive.folder("DEST0000000", "Dest", "root")
    data = os.urandom(700_000)
    drive.file("s1xxxxxxxx", "big.bin", "root", data)
    res, items = scan_items(client, "https://drive.google.com/file/d/s1xxxxxxxx/view")
    jid = repo.create_job(
        kind=KIND_DRIVE_COPY, title="big", items=items, dest_folder_id="DEST0000000", mode="stream"
    )
    item = repo.list_items(jid, folders=False)[0]
    uri = client.start_upload_session("big.bin", "DEST0000000", len(data), "application/octet-stream")
    client._request(
        "PUT", uri, data=data[:262144], headers={"Content-Range": f"bytes 0-262143/{len(data)}"}, ok=(308,)
    )
    repo.update_item(item.id, resume_uri=uri)
    assert DriveCopyEngine(ctx).run(jid, JobControl()) == COMPLETED
    assert dest_tree(drive, "DEST0000000")["big.bin"] == data
    puts = [c for c in drive.calls if c[0] == "PUT"]
    assert len(puts) >= 2


def test_upload_local_folder_and_download_roundtrip(ctx, client, drive, repo, tmp_path):
    src = tmp_path / "Photos"
    (src / "2024" / "trip").mkdir(parents=True)
    (src / "a.txt").write_bytes(b"A")
    (src / "2024" / "b.bin").write_bytes(os.urandom(500_000))
    (src / "2024" / "trip" / "c.txt").write_bytes(b"")
    drive.folder("DEST0000000", "Dest", "root")
    items = scan_local([src])
    assert items[0].is_folder and items[0].rel_path == "Photos"
    jid = repo.create_job(kind=KIND_UPLOAD, title="Photos", items=items, dest_folder_id="DEST0000000")
    assert UploadEngine(ctx).run(jid, JobControl()) == COMPLETED
    tree = dest_tree(drive, "DEST0000000")
    assert tree["Photos/2024/b.bin"] == (src / "2024" / "b.bin").read_bytes()
    assert "Photos/2024/trip/" in tree
    # re-upload is deduplicated
    jid2 = repo.create_job(
        kind=KIND_UPLOAD, title="Photos", items=scan_local([src]), dest_folder_id="DEST0000000"
    )
    UploadEngine(ctx).run(jid2, JobControl())
    assert dest_tree(drive, "DEST0000000") == tree

    # download it back
    photos_id = next(f["id"] for f in drive.children("DEST0000000"))
    res, ditems = scan_items(client, f"https://drive.google.com/drive/folders/{photos_id}")
    out = tmp_path / "out"
    jid3 = repo.create_job(kind=KIND_DOWNLOAD, title="Photos", items=ditems, local_dir=str(out))
    assert DownloadEngine(ctx).run(jid3, JobControl()) == COMPLETED
    assert (out / "Photos" / "2024" / "b.bin").read_bytes() == (src / "2024" / "b.bin").read_bytes()
    assert (out / "Photos" / "2024" / "trip" / "c.txt").read_bytes() == b""
    assert not list(out.rglob("*.dfpart"))


def test_upload_delete_local_after_verified_upload(ctx, client, drive, repo, tmp_path):
    src = tmp_path / "Photos"
    (src / "2024").mkdir(parents=True)
    (src / "a.txt").write_bytes(b"A")
    (src / "2024" / "b.bin").write_bytes(os.urandom(300_000))
    ro = src / "2024" / "ro.txt"
    ro.write_bytes(b"read only")
    os.chmod(ro, 0o444)  # read-only files are deleted too
    drive.folder("DEST0000000", "Dest", "root")
    jid = repo.create_job(
        kind=KIND_UPLOAD,
        title="Photos",
        items=scan_local([src]),
        dest_folder_id="DEST0000000",
        delete_local=1,
    )
    assert UploadEngine(ctx).run(jid, JobControl()) == COMPLETED
    assert len(dest_tree(drive, "DEST0000000")) >= 3
    assert not src.exists()  # every file uploaded -> files and now-empty folders are gone


def test_upload_delete_local_keeps_unuploaded_and_changed_files(ctx, client, drive, repo, tmp_path):
    src = tmp_path / "Mixed"
    (src / "sub").mkdir(parents=True)
    (src / "sub" / "keep.txt").write_bytes(b"k")
    (src / "gone.txt").write_bytes(b"g")
    drive.folder("DEST0000000", "Dest", "root")
    items = scan_local([src])
    (src / "sub" / "late.txt").write_bytes(b"added after the scan")  # never uploaded
    jid = repo.create_job(
        kind=KIND_UPLOAD, title="Mixed", items=items, dest_folder_id="DEST0000000", delete_local=1
    )
    assert UploadEngine(ctx).run(jid, JobControl()) == COMPLETED
    assert not (src / "gone.txt").exists() and not (src / "sub" / "keep.txt").exists()
    assert (src / "sub" / "late.txt").exists()  # not part of the job -> untouched, so its folder stays


def test_upload_without_flag_keeps_local_files(ctx, client, drive, repo, tmp_path):
    f = tmp_path / "keep.txt"
    f.write_bytes(b"data")
    drive.folder("DEST0000000", "Dest", "root")
    jid = repo.create_job(kind=KIND_UPLOAD, title="k", items=scan_local([f]), dest_folder_id="DEST0000000")
    assert UploadEngine(ctx).run(jid, JobControl()) == COMPLETED
    assert f.exists()


def test_delete_helpers(tmp_path):
    from app.core.upload_engine import delete_local_file, prune_empty_dirs

    (tmp_path / "a" / "b").mkdir(parents=True)
    (tmp_path / "a" / "x.txt").write_text("x")
    assert prune_empty_dirs([tmp_path / "a", tmp_path / "a" / "b"]) == 1  # b only; a still has x.txt
    assert delete_local_file(tmp_path / "a" / "x.txt") and delete_local_file(tmp_path / "missing")
    assert prune_empty_dirs([tmp_path / "a"]) == 1


def test_download_resume_partial(ctx, client, drive, repo, tmp_path):
    data = os.urandom(400_000)
    drive.file("s1xxxxxxxx", "big.bin", "root", data)
    res, items = scan_items(client, "https://drive.google.com/file/d/s1xxxxxxxx/view")
    out = tmp_path / "dl"
    out.mkdir()
    (out / "big.bin.dfpart").write_bytes(data[:100_000])
    jid = repo.create_job(kind=KIND_DOWNLOAD, title="big", items=items, local_dir=str(out))
    assert DownloadEngine(ctx).run(jid, JobControl()) == COMPLETED
    assert (out / "big.bin").read_bytes() == data
    assert any(c[0] == "GET" for c in drive.calls)


def test_native_doc_export(ctx, client, drive, repo, tmp_path):
    drive.add("docxxxxxxx1", "Notes", "application/vnd.google-apps.document", parents=["root"])
    res, items = scan_items(client, "https://docs.google.com/document/d/docxxxxxxx1/edit")
    out = tmp_path / "o"
    jid = repo.create_job(kind=KIND_DOWNLOAD, title="Notes", items=items, local_dir=str(out))
    assert DownloadEngine(ctx).run(jid, JobControl()) == COMPLETED
    assert (out / "Notes.docx").exists()


def test_rclone_uses_move_when_deleting_local(repo, tmp_path):
    from app.core.rclone_engine import RcloneUploadEngine

    class FakeRclone:
        def __init__(self):
            self.calls = []

        def run_copy(self, args, control, on_stats):
            self.calls.append(args)
            return 0

    folder = tmp_path / "Dir"
    folder.mkdir()
    (folder / "a.txt").write_text("a")
    single = tmp_path / "one.txt"
    single.write_text("1")
    for delete, verbs in ((0, ["copy", "copyto"]), (1, ["move", "moveto"])):
        jid = repo.create_job(
            kind=KIND_UPLOAD, title="t", items=scan_local([folder, single]), delete_local=delete
        )
        fake = FakeRclone()
        engine = RcloneUploadEngine(repo, None, fake, 4, lambda s: None)  # type: ignore[arg-type]
        engine._copy_all(repo.get_job(jid), tmp_path / "c.conf", JobControl())
        assert [c[0] for c in fake.calls] == verbs
        assert ("--delete-empty-src-dirs" in fake.calls[0]) == bool(delete)
