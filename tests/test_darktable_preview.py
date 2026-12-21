"""Tests for framedex.darktable_preview.

darktable is never run. Two small fake scripts stand in for the paired
installation: a darktable-mcp that speaks the same newline-delimited JSON-RPC
on stdin/stdout, and a darktable-cli that prints a version line. Both record
what they were given and misbehave on request. All files are invented bytes."""

from __future__ import annotations

import json
import os
import signal
import stat
import struct
import subprocess
import sys
import time
import zlib
from pathlib import Path
from typing import Any

import pytest

from framedex import darktable_preview as dp

RAW_BYTES = b"FAKE RAW BYTES, NOT AN IMAGE"
FRAME = "IMG_0412.CR3"


def chunk(kind: bytes, body: bytes) -> bytes:
    crc = zlib.crc32(kind + body)
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", crc)


def make_png(width: int = 3, height: int = 2) -> bytes:
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    rows = b"".join(b"\x00" + b"\x80" * (3 * width) for _ in range(min(height, 4)))
    return (
        dp.PNG_SIGNATURE
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )


# The darktable-mcp body. Constants MODE, LOG, STARTS, PNG and ORIGINAL are
# prepended.
FAKE_BODY = r"""
import base64, json, os, sys, time

def send(obj):
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()

def log(rec):
    with open(LOG, "a") as fh:
        fh.write(json.dumps(rec) + "\n")

with open(STARTS, "a") as fh:
    fh.write(str(os.getpid()) + "\n")
sys.stderr.write("ENGINE-STDERR-SECRET\n")
requests = []
for line in sys.stdin:
    msg = json.loads(line)
    requests.append(msg)
    method = msg.get("method")
    if method == "initialize":
        if MODE == "exit":
            sys.exit(3)
        if MODE == "sleep":
            child = os.fork()
            if child == 0:
                time.sleep(60)
                os._exit(0)
            log({"child": child})
            time.sleep(60)
        if MODE == "server_request":
            send({"jsonrpc": "2.0", "id": 7, "method": "roots/list"})
        if MODE == "notify":
            send({"jsonrpc": "2.0", "method": "notifications/message",
                  "params": {"level": "info", "data": "warming up"}})
        init = {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}},
                "serverInfo": {"name": "darktable-mcp", "version": "0.1.0"}}
        if MODE == "wrong_name":
            init["serverInfo"]["name"] = "other-mcp"
        if MODE == "wrong_protocol":
            init["protocolVersion"] = "2024-11-05"
        if MODE == "no_server_info":
            del init["serverInfo"]
        send({"jsonrpc": "2.0", "id": msg["id"], "result": init})
    elif method == "tools/call":
        path = msg["params"]["arguments"]["input"]["path"]
        with open(path, "rb") as fh:
            data = fh.read()
        log({"argv": sys.argv[1:], "env": dict(os.environ), "cwd": os.getcwd(),
             "pid": os.getpid(), "requests": requests, "path": path,
             "listing": sorted(os.listdir(os.path.dirname(path))),
             "data": data.hex()})
        image = {"type": "image", "mimeType": "image/png",
                 "data": base64.b64encode(PNG).decode()}
        result = {"content": [{"type": "text", "text": "rendered"}, image]}
        if MODE == "huge":
            sys.stdout.write("x" * (20 * 1024 * 1024))
            sys.stdout.flush()
            time.sleep(60)
        elif MODE == "malformed":
            sys.stdout.write("{not json\n")
            sys.stdout.flush()
            continue
        elif MODE == "notpng":
            image["data"] = base64.b64encode(b"not a png").decode()
        elif MODE == "bad_base64":
            image["data"] = "!!!!"
        elif MODE == "no_image":
            result["content"] = [{"type": "text", "text": "rendered"}]
        elif MODE == "two_images":
            result["content"] = [image, image]
        elif MODE == "is_error":
            result["isError"] = True
        elif MODE == "wrong_id":
            msg["id"] = 99
        elif MODE == "touch_original":
            with open(ORIGINAL, "ab") as fh:
                fh.write(b"x")
        elif MODE == "sidecar":  # rewrite the existing foreign sidecar
            with open(ORIGINAL + ".xmp", "w") as fh:
                fh.write("<x/>")
        elif MODE == "new_sidecar":
            with open(ORIGINAL[:-4] + "_01.CR3.xmp", "w") as fh:
                fh.write("<x/>")
        if MODE == "error":
            send({"jsonrpc": "2.0", "id": msg["id"],
                  "error": {"code": -1, "message": "no"}})
        else:
            send({"jsonrpc": "2.0", "id": msg["id"], "result": result})
"""

# The darktable-cli body. Constants MODE, LOG and OUT are prepended.
FAKE_CLI_BODY = r"""
import json, os, sys, time

with open(LOG, "a") as fh:
    fh.write(json.dumps({"argv": sys.argv[1:], "env": dict(os.environ),
                         "cwd": os.getcwd(), "pid": os.getpid()}) + "\n")
sys.stderr.write("CLI-STDERR-SECRET\n")
if MODE == "sleep":
    child = os.fork()
    if child == 0:
        time.sleep(60)
        os._exit(0)
    with open(LOG, "a") as fh:
        fh.write(json.dumps({"child": child}) + "\n")
    time.sleep(60)
if MODE == "linger":  # closes stdout, then does not exit
    os.write(1, OUT)
    os.close(1)
    time.sleep(60)
if MODE == "huge":
    sys.stdout.write("darktable 5.8.0\n" + "x" * (200 * 1024))
    sys.stdout.flush()
    sys.exit(0)
sys.stdout.buffer.write(OUT)
sys.stdout.flush()
sys.exit(1 if MODE == "nonzero" else 0)
"""


class Setup:
    def __init__(self, tmp_path: Path) -> None:
        self.tmp = tmp_path
        self.collection = tmp_path / "collected"
        self.collection.mkdir()
        self.raw = self.collection / FRAME
        self.raw.write_bytes(RAW_BYTES)
        # Sibling sidecars must never reach the engine.
        (self.collection / (FRAME + ".xmp")).write_text("<foreign edit/>")
        (self.collection / "IMG_0412.xmp").write_text("<foreign edit/>")
        bindir = tmp_path / "bin"
        bindir.mkdir(mode=0o755)
        self.engine = bindir / "darktable-mcp"
        self.cli = bindir / "darktable-cli"
        self.log = tmp_path / "engine-log.jsonl"
        self.starts = tmp_path / "engine-starts.txt"
        self.cli_log = tmp_path / "cli-log.jsonl"
        self.output = tmp_path / "out"

    def fake(
        self,
        mode: str = "ok",
        png: bytes | None = None,
        cli_mode: str = "ok",
        version: bytes = b"darktable 5.8.0\nCopyright (c) invented\n",
    ) -> Path:
        header = (
            f"#!{sys.executable} -I\n"
            f"MODE = {mode!r}\nLOG = {str(self.log)!r}\n"
            f"STARTS = {str(self.starts)!r}\n"
            f"PNG = {(png if png is not None else make_png())!r}\n"
            f"ORIGINAL = {str(self.raw)!r}\n"
        )
        self.engine.write_text(header + FAKE_BODY)
        self.engine.chmod(0o755)
        self.fake_cli(cli_mode, version)
        return self.engine

    def fake_cli(self, mode: str = "ok", version: bytes = b"darktable 5.8.0\n") -> Path:
        header = (
            f"#!{sys.executable} -I\n"
            f"MODE = {mode!r}\nLOG = {str(self.cli_log)!r}\nOUT = {version!r}\n"
        )
        self.cli.write_text(header + FAKE_CLI_BODY)
        self.cli.chmod(0o755)
        return self.cli

    def records(self) -> list[dict[str, Any]]:
        if not self.log.exists():
            return []
        return [json.loads(x) for x in self.log.read_text().splitlines()]

    def cli_records(self) -> list[dict[str, Any]]:
        if not self.cli_log.exists():
            return []
        return [json.loads(x) for x in self.cli_log.read_text().splitlines()]

    def engine_starts(self) -> int:
        return len(self.starts.read_text().split()) if self.starts.exists() else 0

    def snapshot(self) -> dict[str, bytes]:
        return {p.name: p.read_bytes() for p in sorted(self.collection.iterdir())}

    def run(
        self, plus: bool = False, timeout: float = 20.0, probe_timeout: float = 20.0
    ) -> list[Path]:
        return dp.make_preview(
            self.collection,
            FRAME,
            self.output,
            self.engine,
            self.cli,
            plus,
            timeout,
            probe_timeout,
        )


@pytest.fixture
def s(tmp_path: Path) -> Setup:
    return Setup(tmp_path)


# ---------------------------------------------------------------------------
# Success
# ---------------------------------------------------------------------------


def test_neutral_render_is_isolated_and_written(s: Setup) -> None:
    s.fake()
    before = s.snapshot()
    written = s.run()

    assert [p.name for p in written] == ["neutral.png"]
    assert (s.output / "neutral.png").read_bytes() == make_png()
    assert sorted(p.name for p in s.output.iterdir()) == ["neutral.png"]
    assert s.snapshot() == before  # originals and foreign sidecars untouched

    (rec,) = s.records()
    # The engine saw only a disposable copy, alone, with no XMP and no name.
    assert rec["listing"] == ["frame.cr3"]
    assert bytes.fromhex(rec["data"]) == RAW_BYTES
    everything = json.dumps(rec)
    assert str(s.collection) not in everything
    assert "IMG_0412" not in everything
    # Exact arguments, with private config and cache dirs.
    scratch = Path(rec["path"]).parent.parent
    work = scratch / "run0"
    assert rec["argv"] == [
        "--read-only", "--core", "--library", ":memory:",
        "--configdir", str(work / "config"), "--cachedir", str(work / "cache"),
        "--disable-opencl", "--conf", "write_sidecar_files=never",
    ]  # fmt: skip
    env = rec["env"]
    assert env["HOME"] == str(work / "home") == rec["cwd"]
    assert env["TMPDIR"] == str(work / "tmp")
    assert env["OMP_NUM_THREADS"] == "2"
    assert env["PATH"] == "/usr/bin:/bin"
    # Exactly one fixed protocol sequence and one render call.
    methods = [r.get("method") for r in rec["requests"]]
    assert methods == ["initialize", "notifications/initialized", "tools/call"]
    init = rec["requests"][0]
    assert init["id"] == 1 and init["params"] == {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "fdx", "version": "1"},
    }
    call = rec["requests"][2]
    assert call["id"] == 2
    assert call["params"] == {
        "name": "render",
        "arguments": {
            "input": {"path": rec["path"]},
            "width": 450,
            "height": 450,
            "stack": [],
        },
    }
    assert not scratch.exists()  # scratch is cleaned up

    # darktable-cli ran once, only as --version, isolated the same way and
    # before darktable-mcp saw anything.
    (probe,) = s.cli_records()
    assert probe["argv"] == ["--version"]
    probe_work = scratch / "probe"
    assert probe["env"]["HOME"] == str(probe_work / "home") == probe["cwd"]
    assert probe["env"]["TMPDIR"] == str(probe_work / "tmp")
    assert sorted(probe["env"]) == sorted(env)  # same replaced environment
    assert probe["env"]["PATH"] == "/usr/bin:/bin"
    assert str(s.collection) not in json.dumps(probe)
    assert "IMG_0412" not in json.dumps(probe)


def test_plus_one_ev_uses_a_fresh_process(s: Setup) -> None:
    s.fake()
    written = s.run(plus=True)
    assert [p.name for p in written] == ["neutral.png", "plus1ev.png"]
    neutral, plus = s.records()
    assert neutral["pid"] != plus["pid"]
    assert neutral["env"]["HOME"] != plus["env"]["HOME"]
    assert neutral["requests"][2]["params"]["arguments"]["stack"] == []
    assert plus["requests"][2]["params"]["arguments"]["stack"] == [
        {"operation": "exposure", "params": {"exposure": 1.0}}
    ]


def test_notifications_before_the_answer_are_skipped(s: Setup) -> None:
    s.fake("notify")
    assert [p.name for p in s.run()] == ["neutral.png"]


# ---------------------------------------------------------------------------
# Refused before darktable starts
# ---------------------------------------------------------------------------


def test_refuses_relative_engine(s: Setup) -> None:
    s.fake()
    relative_mcp, relative_cli = Path("bin/darktable-mcp"), Path("bin/darktable-cli")
    with pytest.raises(dp.UsageError, match="absolute"):
        dp.make_preview(s.collection, FRAME, s.output, relative_mcp, s.cli)
    with pytest.raises(dp.UsageError, match="absolute"):
        dp.make_preview(s.collection, FRAME, s.output, s.engine, relative_cli)


def test_refuses_symlinked_engine(s: Setup) -> None:
    s.fake()
    link = s.engine.parent / "dt-link"
    link.symlink_to(s.engine)
    with pytest.raises(dp.UsageError, match="link"):
        dp.make_preview(s.collection, FRAME, s.output, link, s.cli)


def test_refuses_symlinked_cli(s: Setup) -> None:
    s.fake()
    real = s.tmp / "elsewhere"
    real.mkdir(mode=0o755)
    s.cli.rename(real / "darktable-cli")
    s.cli.symlink_to(real / "darktable-cli")
    with pytest.raises(dp.UsageError, match="link"):
        s.run()
    assert s.cli_records() == [] and s.engine_starts() == 0


def test_refuses_engine_writable_by_others(s: Setup) -> None:
    s.fake()
    s.engine.chmod(0o775)
    with pytest.raises(dp.UsageError, match="writable"):
        s.run()


def test_refuses_engine_in_shared_folder(s: Setup) -> None:
    s.fake()
    s.engine.parent.chmod(0o777)
    try:
        with pytest.raises(dp.UsageError, match="folder is writable"):
            s.run()
    finally:
        s.engine.parent.chmod(0o755)


def test_refuses_engine_inside_collection(s: Setup) -> None:
    s.fake()
    # Private folder, so the folder-permission check passes under any umask.
    s.collection.chmod(0o700)
    for exe in (s.engine, s.cli):
        inside = s.collection / exe.name
        inside.write_bytes(exe.read_bytes())
        inside.chmod(0o755)
    with pytest.raises(dp.UsageError, match="outside the collection"):
        dp.make_preview(
            s.collection,
            FRAME,
            s.output,
            s.collection / "darktable-mcp",
            s.collection / "darktable-cli",
        )


@pytest.mark.parametrize(
    "frame", ["", "..", "sub/IMG_0412.CR3", "IMG_0412.xmp", "MISSING.CR3"]
)
def test_refuses_bad_frame_names(s: Setup, frame: str) -> None:
    s.fake()
    with pytest.raises(dp.UsageError):
        dp.make_preview(s.collection, frame, s.output, s.engine, s.cli)
    assert s.records() == []


def test_refuses_symlinked_frame(s: Setup) -> None:
    s.fake()
    (s.collection / "LINK.CR3").symlink_to(s.raw)
    with pytest.raises(dp.UsageError, match="link"):
        dp.make_preview(s.collection, "LINK.CR3", s.output, s.engine, s.cli)


def test_refuses_symlinked_collection(s: Setup) -> None:
    s.fake()
    link = s.tmp / "collected-link"
    link.symlink_to(s.collection)
    with pytest.raises(dp.UsageError, match="link"):
        dp.make_preview(link, FRAME, s.output, s.engine, s.cli)


def test_refuses_names_differing_only_in_case(s: Setup) -> None:
    s.fake()
    (s.collection / FRAME.lower()).write_bytes(b"other")
    with pytest.raises(dp.UsageError, match="ambiguous"):
        s.run()


def test_refuses_existing_output(s: Setup) -> None:
    s.fake()
    s.output.mkdir()
    (s.output / "neutral.png").write_bytes(b"keep me")
    with pytest.raises(dp.UsageError, match="already exists"):
        s.run()
    assert (s.output / "neutral.png").read_bytes() == b"keep me"


def test_refuses_engine_reached_through_a_link_into_the_collection(s: Setup) -> None:
    s.fake()
    tools = s.collection / "tools"
    tools.mkdir()
    tools.chmod(0o755)
    for exe in (s.engine, s.cli):
        inside = tools / exe.name
        inside.write_bytes(exe.read_bytes())
        inside.chmod(0o755)
    alias = s.tmp / "tools-link"
    alias.symlink_to(tools)
    mcp, cli = alias / "darktable-mcp", alias / "darktable-cli"
    with pytest.raises(dp.UsageError, match="outside the collection"):
        dp.make_preview(s.collection, FRAME, s.output, mcp, cli)
    assert s.cli_records() == [] and s.engine_starts() == 0


def test_refuses_output_inside_collection(s: Setup) -> None:
    s.fake()
    with pytest.raises(dp.UsageError, match="outside the collection"):
        dp.make_preview(s.collection, FRAME, s.collection / "out", s.engine, s.cli)


def test_refuses_oversized_raw(s: Setup, monkeypatch: pytest.MonkeyPatch) -> None:
    s.fake()
    monkeypatch.setattr(dp, "MAX_RAW_BYTES", 4)
    with pytest.raises(dp.UsageError, match="size limit"):
        s.run()


# ---------------------------------------------------------------------------
# Paired installation: refused before anything runs
# ---------------------------------------------------------------------------


def test_refuses_missing_companion_cli(s: Setup) -> None:
    s.fake()
    s.cli.unlink()
    with pytest.raises(dp.UsageError, match="darktable-cli executable does not"):
        s.run()
    assert s.engine_starts() == 0 and s.records() == []


def test_refuses_cli_in_another_folder(s: Setup) -> None:
    s.fake()
    other = s.tmp / "other-install"
    other.mkdir(mode=0o755)
    moved = other / "darktable-cli"
    s.cli.rename(moved)
    with pytest.raises(dp.UsageError, match="same folder"):
        dp.make_preview(s.collection, FRAME, s.output, s.engine, moved)
    assert s.cli_records() == [] and s.engine_starts() == 0


def test_refuses_cli_reached_through_a_linked_folder(s: Setup) -> None:
    s.fake()
    alias = s.tmp / "bin-alias"
    alias.symlink_to(s.engine.parent)
    aliased_cli = alias / "darktable-cli"
    with pytest.raises(dp.UsageError, match="same folder"):
        dp.make_preview(s.collection, FRAME, s.output, s.engine, aliased_cli)
    assert s.cli_records() == []


@pytest.mark.parametrize(
    ("mcp_name", "cli_name", "message"),
    [
        ("darktable", "darktable-cli", "called darktable-mcp"),
        ("darktable-mcp", "darktable-cli2", "called darktable-cli"),
        ("darktable-mcp", "darktable-mcp", "called darktable-cli"),
    ],
)
def test_refuses_unexpected_executable_names(
    s: Setup, mcp_name: str, cli_name: str, message: str
) -> None:
    s.fake()
    folder = s.engine.parent
    mcp, cli = folder / mcp_name, folder / cli_name
    if mcp != s.engine:
        mcp.write_bytes(s.engine.read_bytes())
        mcp.chmod(0o755)
    if cli not in (s.cli, s.engine):
        cli.write_bytes(s.cli.read_bytes())
        cli.chmod(0o755)
    with pytest.raises(dp.UsageError, match=message):
        dp.make_preview(s.collection, FRAME, s.output, mcp, cli)
    assert s.cli_records() == [] and s.engine_starts() == 0


def test_refuses_cli_writable_by_others(s: Setup) -> None:
    s.fake()
    s.cli.chmod(0o777)
    with pytest.raises(dp.UsageError, match="darktable-cli executable is writable"):
        s.run()
    assert s.cli_records() == []


# ---------------------------------------------------------------------------
# darktable-cli --version gate: the RAW is never copied or sent on failure
# ---------------------------------------------------------------------------


def _assert_raw_never_sent(s: Setup, before: dict[str, bytes]) -> None:
    assert s.engine_starts() == 0  # darktable-mcp never started
    assert s.records() == []
    assert not s.output.exists()
    assert s.snapshot() == before
    for rec in s.cli_records():
        if "cwd" in rec:  # cwd is <scratch>/probe/home
            scratch = Path(rec["cwd"]).parent.parent
            assert not scratch.exists()  # scratch, probe included, is gone
            assert not (scratch / "in").exists()


@pytest.mark.parametrize(
    "version",
    [
        b"darktable 5.8.0\n",
        b"darktable 5.8.0",
        b"darktable 5.8.0\r\nmore\n",
        b"darktable 5.8.12\nCopyright\n",
    ],
)
def test_accepts_stable_5_8(s: Setup, version: bytes) -> None:
    s.fake(version=version)
    assert [p.name for p in s.run()] == ["neutral.png"]


@pytest.mark.parametrize(
    "version",
    [
        b"",
        b"\n",
        b"darktable 5.6.2\n",
        b"darktable 5.9.0\n",
        b"darktable 4.8.0\n",
        b"darktable 15.8.0\n",
        b"darktable 5.8\n",
        b"darktable 5.8.01\n",
        b"darktable 5.8.0rc1\n",
        b"darktable 5.8.0+42~g0123abcd\n",
        b"darktable 5.8.0-dirty\n",
        b"darktable  5.8.0\n",
        b" darktable 5.8.0\n",
        b"this is darktable 5.8.0\n",
        b"darktable-cli 5.8.0\n",
        b"Copyright\ndarktable 5.8.0\n",
        "darktable 5.8.\u0661\n".encode(),  # a non-ASCII digit
        b"\xffdarktable 5.8.0\n",
    ],
)
def test_refuses_unsupported_version(s: Setup, version: bytes) -> None:
    s.fake(version=version)
    before = s.snapshot()
    with pytest.raises(dp.UsageError, match=r"stable darktable 5\.8\.x"):
        s.run()
    _assert_raw_never_sent(s, before)


@pytest.mark.parametrize(
    ("cli_mode", "message"),
    [
        ("nonzero", "--version failed"),
        ("huge", "too much output"),
    ],
)
def test_version_probe_failures(s: Setup, cli_mode: str, message: str) -> None:
    s.fake(cli_mode=cli_mode)
    before = s.snapshot()
    with pytest.raises(dp.RenderError, match=message):
        s.run()
    _assert_raw_never_sent(s, before)


def test_version_probe_that_will_not_start(s: Setup) -> None:
    s.fake()
    s.cli.write_bytes(b"\x00not an executable format\n")
    s.cli.chmod(0o755)
    before = s.snapshot()
    with pytest.raises(dp.RenderError, match="could not be started"):
        s.run()
    _assert_raw_never_sent(s, before)


def test_version_probe_timeout_kills_the_whole_process_group(s: Setup) -> None:
    s.fake(cli_mode="sleep")
    before = s.snapshot()
    start = time.monotonic()
    with pytest.raises(dp.RenderError, match="darktable-cli timed out"):
        s.run(probe_timeout=1.0)
    assert time.monotonic() - start < 10
    _assert_raw_never_sent(s, before)
    if sys.platform.startswith("linux"):
        child = next(r["child"] for r in s.cli_records() if "child" in r)
        deadline = time.monotonic() + 5
        while not _gone(child) and time.monotonic() < deadline:
            time.sleep(0.05)
        assert _gone(child)


def test_version_probe_that_lingers_after_answering_times_out(s: Setup) -> None:
    s.fake(cli_mode="linger")
    before = s.snapshot()
    with pytest.raises(dp.RenderError, match="darktable-cli timed out"):
        s.run(probe_timeout=1.0)
    _assert_raw_never_sent(s, before)


# ---------------------------------------------------------------------------
# darktable-mcp command line and initialize answer
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "drop",
    [
        ("--read-only",),
        ("--core",),
        ("--library", ":memory:"),
        ("--conf", "write_sidecar_files=never"),
    ],
)
def test_mandatory_engine_flags_cannot_be_dropped(
    s: Setup, monkeypatch: pytest.MonkeyPatch, drop: tuple[str, ...]
) -> None:
    s.fake()
    args = list(dp.ENGINE_ARGS)
    i = args.index(drop[0])
    del args[i : i + len(drop)]
    monkeypatch.setattr(dp, "ENGINE_ARGS", tuple(args))
    with pytest.raises(dp.UsageError, match="mandatory safety flag"):
        s.run()
    assert s.cli_records() == [] and s.engine_starts() == 0


@pytest.mark.parametrize(
    "extra",
    [
        ("--library", "/tmp/library.db"),
        ("--conf", "write_sidecar_files=on import"),
        ("--conf",),
    ],
)
def test_conflicting_engine_flags_are_refused(
    s: Setup, monkeypatch: pytest.MonkeyPatch, extra: tuple[str, ...]
) -> None:
    s.fake()
    monkeypatch.setattr(dp, "ENGINE_ARGS", (*dp.ENGINE_ARGS, *extra))
    with pytest.raises(dp.UsageError, match="mandatory safety flag"):
        s.run()
    assert s.engine_starts() == 0


def test_shipped_engine_flags_pass_the_check() -> None:
    dp.check_engine_args(dp.ENGINE_ARGS)


@pytest.mark.parametrize(
    ("mode", "message"),
    [
        ("wrong_name", "did not identify as darktable-mcp"),
        ("no_server_info", "did not identify as darktable-mcp"),
        ("wrong_protocol", "unsupported protocol"),
    ],
)
def test_unexpected_initialize_answer_stops_before_the_raw_is_sent(
    s: Setup, mode: str, message: str
) -> None:
    s.fake(mode)
    before = s.snapshot()
    with pytest.raises(dp.RenderError, match=message):
        s.run()
    assert s.engine_starts() == 1
    assert s.records() == []  # no tools/call, so the copy's path was never sent
    assert not s.output.exists()
    assert s.snapshot() == before


# ---------------------------------------------------------------------------
# darktable failures: nothing is written, originals stay as they were
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("mode", "message"),
    [
        ("exit", "exited before answering"),
        ("huge", "oversized"),
        ("malformed", "malformed"),
        ("notpng", "valid PNG"),
        ("bad_base64", "malformed image"),
        ("no_image", "exactly one PNG"),
        ("two_images", "exactly one PNG"),
        ("is_error", "could not render"),
        ("error", "reported an error"),
        ("wrong_id", "unexpected message"),
        ("server_request", "unexpected message"),
        ("touch_original", "changed"),
        ("sidecar", "changed"),
        ("new_sidecar", "changed"),
    ],
)
def test_failures_write_nothing(s: Setup, mode: str, message: str) -> None:
    s.fake(mode)
    before = s.snapshot()
    with pytest.raises(dp.RenderError, match=message):
        s.run(plus=True)
    assert not s.output.exists()
    if mode not in ("touch_original", "sidecar", "new_sidecar"):
        assert s.snapshot() == before


def test_png_larger_than_requested_is_refused(s: Setup) -> None:
    s.fake(png=make_png(4000, 10))
    with pytest.raises(dp.RenderError, match="unexpected size"):
        s.run()
    assert not s.output.exists()


def _gone(pid: int) -> bool:
    try:
        status = Path(f"/proc/{pid}/status").read_text()
    except OSError:
        return True
    return "\nState:\tZ" in status


def test_timeout_kills_the_whole_process_group(s: Setup) -> None:
    s.fake("sleep")
    start = time.monotonic()
    with pytest.raises(dp.RenderError, match="timed out"):
        s.run(timeout=1.0)
    assert time.monotonic() - start < 10
    assert not s.output.exists()
    if sys.platform.startswith("linux"):
        (rec,) = s.records()
        deadline = time.monotonic() + 5
        while not _gone(rec["child"]) and time.monotonic() < deadline:
            time.sleep(0.05)
        assert _gone(rec["child"])


def test_ctrl_c_during_shutdown_grace_still_kills_and_reaps(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    proc = subprocess.Popen(
        [sys.executable, "-I", "-c", "import time; time.sleep(60)"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        start_new_session=True,
    )
    real_wait = proc.wait

    def wait(timeout: float | None = None) -> int:
        if timeout is not None:
            raise KeyboardInterrupt
        return real_wait()

    monkeypatch.setattr(proc, "wait", wait)
    with pytest.raises(KeyboardInterrupt):
        dp._stop(proc, dp.SHUTDOWN_SEC)
    assert proc.returncode == -signal.SIGKILL
    assert proc.stdout is not None and proc.stdout.closed


def _respond(data: bytes) -> dict[str, Any]:
    r, w = os.pipe()
    os.write(w, data)
    os.close(w)
    reader = dp._Reader(r, time.monotonic() + 5)
    try:
        return reader.response(1)
    finally:
        reader.close()
        os.close(r)


def test_reader_accepts_an_integer_id() -> None:
    assert _respond(b'{"jsonrpc":"2.0","id":1,"result":{"ok":1}}\n') == {"ok": 1}


@pytest.mark.parametrize("rid", [b"true", b"1.0", b'"1"'])
def test_reader_matches_ids_strictly(rid: bytes) -> None:
    with pytest.raises(dp.RenderError, match="unexpected message"):
        _respond(b'{"jsonrpc":"2.0","id":' + rid + b',"result":{}}\n')


def test_reader_refuses_an_oversized_line_that_arrives_with_its_newline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(dp, "MAX_LINE_BYTES", 16)
    with pytest.raises(dp.RenderError, match="oversized"):
        _respond(b'{"jsonrpc":"2.0","id":1,"result":{}}\n')


def test_scratch_is_removed_after_failure(s: Setup) -> None:
    s.fake("notpng")
    with pytest.raises(dp.RenderError):
        s.run()
    (rec,) = s.records()
    assert not Path(rec["path"]).parent.parent.exists()


# ---------------------------------------------------------------------------
# PNG checks
# ---------------------------------------------------------------------------


IHDR = chunk(b"IHDR", struct.pack(">IIBBBBB", 3, 2, 8, 2, 0, 0, 0))
IDAT = chunk(b"IDAT", zlib.compress(b"\x00" + b"\x80" * 9))
IEND = chunk(b"IEND", b"")


def png_of(*chunks: bytes) -> bytes:
    return dp.PNG_SIGNATURE + b"".join(chunks)


def test_check_png_accepts_a_complete_png() -> None:
    dp.check_png(make_png())
    plte, text = chunk(b"PLTE", b"\x00" * 3), chunk(b"tEXt", b"k\x00v")
    dp.check_png(png_of(IHDR, plte, chunk(b"IDAT", b""), IDAT, text, IEND))


@pytest.mark.parametrize(
    "data",
    [
        png_of(IHDR, IEND),  # no IDAT
        png_of(IHDR, chunk(b"IDAT", b""), IEND),  # only an empty IDAT
        png_of(IHDR, IDAT, chunk(b"tEXt", b"k\x00v"), IDAT, IEND),  # split IDATs
        png_of(IHDR, IDAT, chunk(b"PLTE", b"\x00" * 3), IEND),  # PLTE after IDAT
        png_of(IHDR, chunk(b"PLTE", b"\x00" * 3) * 2, IDAT, IEND),  # two PLTEs
        png_of(IHDR, IHDR, IDAT, IEND),  # second IHDR
        png_of(IHDR, chunk(b"QQQQ", b""), IDAT, IEND),  # unknown critical chunk
    ],
)
def test_check_png_refuses_bad_chunk_structure(data: bytes) -> None:
    with pytest.raises(dp.RenderError):
        dp.check_png(data)


@pytest.mark.parametrize(
    "data",
    [
        b"",
        make_png()[:-3],  # truncated
        make_png() + b"junk",  # trailing bytes
        make_png()[:29] + bytes([make_png()[29] ^ 1]) + make_png()[30:],  # IHDR CRC
        make_png()[:-12],  # no IEND
        make_png(0, 1),
        make_png(451, 1),
    ],
)
def test_check_png_refuses_bad_data(data: bytes) -> None:
    with pytest.raises(dp.RenderError):
        dp.check_png(data)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _argv(s: Setup, *extra: str) -> list[str]:
    return [
        "--collection", str(s.collection), "--frame", FRAME,
        "--output", str(s.output), "--darktable", str(s.engine),
        "--darktable-cli", str(s.cli), *extra,
    ]  # fmt: skip


def test_main_success(s: Setup, capsys: pytest.CaptureFixture[str]) -> None:
    s.fake()
    assert dp.main(_argv(s, "--plus-one-ev")) == 0
    out = capsys.readouterr().out
    assert "neutral.png" in out and "plus1ev.png" in out
    assert FRAME not in out and str(s.collection) not in out


def test_main_errors_never_echo_input_or_engine_output(
    s: Setup, capsys: pytest.CaptureFixture[str]
) -> None:
    s.fake("exit")
    assert dp.main(_argv(s)) == 1
    err = capsys.readouterr().err
    assert "Nothing was written" in err
    for secret in (FRAME, "IMG_0412", str(s.collection), "ENGINE-STDERR-SECRET"):
        assert secret not in err


def test_main_usage_error(s: Setup, capsys: pytest.CaptureFixture[str]) -> None:
    s.fake()
    s.output.mkdir()
    assert dp.main(_argv(s)) == 2
    assert str(s.output) not in capsys.readouterr().err


def test_main_unsupported_version_is_refused_without_echo(
    s: Setup, capsys: pytest.CaptureFixture[str]
) -> None:
    s.fake(version=b"darktable 5.9.0 ECHO-ME\n")
    assert dp.main(_argv(s)) == 2
    err = capsys.readouterr().err
    assert "stable darktable 5.8.x" in err
    secrets = ("ECHO-ME", "5.9.0", "CLI-STDERR-SECRET", FRAME, str(s.collection))
    for secret in secrets:
        assert secret not in err
    assert s.engine_starts() == 0


def test_main_requires_the_companion_cli(
    s: Setup, capsys: pytest.CaptureFixture[str]
) -> None:
    s.fake()
    argv = _argv(s)
    i = argv.index("--darktable-cli")
    del argv[i : i + 2]
    with pytest.raises(SystemExit) as exc:
        dp.main(argv)
    assert exc.value.code == 2
    assert "--darktable-cli" in capsys.readouterr().err
    assert s.cli_records() == [] and s.engine_starts() == 0


def test_written_files_are_new_regular_files(s: Setup) -> None:
    s.fake()
    for path in s.run(plus=True):
        assert stat.S_ISREG(os.lstat(path).st_mode)
        dp.check_png(path.read_bytes())


def test_outputs_are_private_under_a_permissive_umask(tmp_path: Path) -> None:
    out = tmp_path / "out"
    old = os.umask(0)
    try:
        (path,) = dp._write_outputs(out, {"neutral": make_png()})
    finally:
        os.umask(old)
    assert stat.S_IMODE(os.lstat(out).st_mode) == 0o700
    assert stat.S_IMODE(os.lstat(path).st_mode) == 0o600


def test_copy_frame_refuses_a_growing_source_without_extra_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    raw = tmp_path / "frame.cr3"
    raw.write_bytes(RAW_BYTES)
    before = os.lstat(raw)
    real_read = os.read
    grown: list[bool] = []

    def read(fd: int, n: int) -> bytes:
        data = real_read(fd, n)
        if not grown:  # grow once, after the first read
            grown.append(True)
            with raw.open("ab") as fh:
                fh.write(b"extra")
        return data

    monkeypatch.setattr(os, "read", read)
    dest = tmp_path / "copy.cr3"
    with pytest.raises(dp.RenderError):
        dp.copy_frame(raw, before, dest)
    assert dest.read_bytes() == RAW_BYTES  # nothing past the checked size
