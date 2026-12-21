"""
framedex.darktable_preview — optional isolated darktable second look at one frame.

Experimental and unreleased. Step 4 of docs/superpowers/specs/2026-12-21-darktable.md.
Renders one RAW file from a collected set with a darktable installation the
person names explicitly as a pair: a darktable-mcp executable, spoken to on
stdin/stdout, and the darktable-cli in the same folder, used only to read
the version:

    python -m framedex.darktable_preview --collection /new/collected-set \\
        --frame IMG_0412.CR3 --output /new/folder \\
        --darktable ~/dt-5.8/darktable-mcp \\
        --darktable-cli ~/dt-5.8/darktable-cli [--plus-one-ev]

It writes neutral.png (an empty edit stack) and, on request, plus1ev.png
(one exposure +1.0 EV step, rendered by a fresh process) into a new folder.

Guarantees:
- only the two executables the person named are run. Before the RAW is even
  copied, darktable-cli --version must report stable darktable 5.8.x, in the
  same scratch isolation and bounds as a render. Before the RAW's path is
  sent, darktable-mcp must answer initialize as "darktable-mcp" with a
  supported protocol. Neither check proves the two files are one build:
  trust in the pair stays the person's
- the original is only read. darktable gets a disposable copy, without any
  XMP, in a short-lived scratch folder with private config, cache and home.
  The original's path and name are never passed to it
- only the named file directly inside the named folder is read. No path comes
  from JSON, symlinks are refused
- --read-only, --core, --library :memory: and --conf write_sidecar_files=never
  are always on darktable-mcp's command line
- only one fixed tool call ("render") with a fixed stack per process
- wall time, CPU time, memory, file size, open files and stdout are bounded
- outputs are written only after every check passed, each file is created
  new, and nothing is written beside the originals
- no install, network access, model call or persistent edit
"""

from __future__ import annotations

import argparse
import base64
import binascii
import contextlib
import json
import os
import re
import selectors
import shutil
import signal
import stat
import struct
import subprocess
import sys
import tempfile
import time
import unicodedata
import zlib
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from framedex.darktable import RAW_EXTENSIONS

# darktable-mcp arguments, as run with the official 5.8.0 Linux package.
# {config} and {cache} are replaced with private scratch folders.
ENGINE_ARGS = (
    "--read-only", "--core", "--library", ":memory:",
    "--configdir", "{config}", "--cachedir", "{cache}",
    "--disable-opencl", "--conf", "write_sidecar_files=never",
)  # fmt: skip
MCP_NAME = "darktable-mcp"  # required file name of the MCP executable
CLI_NAME = "darktable-cli"  # required file name of its companion, same folder
MCP_SERVER_NAME = "darktable-mcp"  # serverInfo.name required in initialize
PROTOCOL_VERSION = "2025-06-18"  # MCP revision sent in initialize
SUPPORTED_PROTOCOLS = (PROTOCOL_VERSION,)  # revisions accepted in the answer
# First line of darktable-cli --version: stable 5.8.x only, no rc or dev suffix.
VERSION_LINE = re.compile(r"darktable (5\.8\.(?:0|[1-9][0-9]*))", re.ASCII)
PROBE_TIMEOUT_SEC = 30.0  # wall time for darktable-cli --version
MAX_VERSION_BYTES = 64 * 1024  # all stdout of darktable-cli --version
RENDER_SIZE = 450  # width and height bound passed to render, in pixels
NEUTRAL_STACK: list[dict[str, Any]] = []  # empty edit stack
PLUS_ONE_EV_STACK: list[dict[str, Any]] = [
    {"operation": "exposure", "params": {"exposure": 1.0}}
]
OUTPUT_NAMES = {"neutral": "neutral.png", "plus1ev": "plus1ev.png"}

RENDER_TIMEOUT_SEC = 180.0  # wall time for one darktable process
SHUTDOWN_SEC = 5.0  # grace after closing stdin before the process group is killed
CPU_LIMIT_SEC = 360  # RLIMIT_CPU of the engine (two threads for the wall time)
MEMORY_LIMIT_BYTES = 8 * 1024**3  # RLIMIT_AS of the engine (address space)
FILE_SIZE_LIMIT_BYTES = 512 * 1024**2  # RLIMIT_FSIZE, largest file it may write
OPEN_FILES_LIMIT = 1024  # RLIMIT_NOFILE of the engine
ENGINE_THREADS = "2"  # OMP_NUM_THREADS of the engine
MAX_RAW_BYTES = 1024**3  # largest RAW file that is copied
FREE_SPACE_MARGIN = 256 * 1024**2  # scratch space needed beyond the RAW copy
MAX_LINE_BYTES = 8 * 1024**2  # longest stdout message accepted
MAX_STDOUT_BYTES = 16 * 1024**2  # all stdout of one process together
MAX_MESSAGES = 64  # stdout messages read from one process
MAX_PNG_BYTES = 4 * 1024**2  # largest decoded PNG accepted
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
SCRATCH_PREFIX = "fdx-darktable-"


class UsageError(Exception):
    """The run was refused before darktable started."""


class RenderError(Exception):
    """darktable failed, misbehaved or the source changed. Nothing was written."""


# ---------------------------------------------------------------------------
# Checks
# ---------------------------------------------------------------------------


def _inside(path: Path, folder: Path) -> bool:
    """True when path is folder or below it, by file identity."""
    for candidate in (path, *path.parents):
        try:
            if os.path.samefile(candidate, folder):
                return True
        except OSError:
            continue
    return False


def check_engine(engine: Path, label: str = MCP_NAME) -> Path:
    """The executable must be an absolute, non-symlinked regular file the user
    can run, owned by the user or root and writable by nobody else, in a folder
    nobody else can write."""
    if not engine.is_absolute():
        raise UsageError(f"the {label} path must be absolute")
    try:
        st = os.lstat(engine)
        parent = os.stat(engine.parent)
    except OSError as e:
        raise UsageError(f"the {label} executable does not exist") from e
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
        raise UsageError(f"the {label} executable must be a regular file, not a link")
    if not os.access(engine, os.X_OK):
        raise UsageError(f"the {label} executable is not executable")
    trusted = (0, os.getuid())
    if st.st_uid not in trusted or st.st_mode & 0o022:
        raise UsageError(f"the {label} executable is writable by other users")
    if parent.st_uid not in trusted or parent.st_mode & 0o022:
        raise UsageError(f"the {label} folder is writable by other users")
    return engine


def check_pair(engine: Path, cli: Path) -> tuple[Path, Path]:
    """Both named executables pass check_engine, are named darktable-mcp and
    darktable-cli, and sit side by side in the same folder. This is all a
    file check can say: it cannot prove they come from one build."""
    check_engine(engine, MCP_NAME)
    check_engine(cli, CLI_NAME)
    if engine.name != MCP_NAME:
        raise UsageError(f"--darktable must name an executable called {MCP_NAME}")
    if cli.name != CLI_NAME:
        raise UsageError(f"--darktable-cli must name an executable called {CLI_NAME}")
    same_folder = os.path.normpath(engine.parent) == os.path.normpath(cli.parent)
    if not same_folder or not os.path.samefile(engine.parent, cli.parent):
        raise UsageError(f"{CLI_NAME} must be in the same folder as {MCP_NAME}")
    return engine, cli


def check_engine_args(args: Sequence[str]) -> None:
    """darktable-mcp's command line must keep --read-only, --core, exactly one
    --library :memory: and exactly one write_sidecar_files setting, =never."""
    args = list(args)

    def values(flag: str) -> list[str | None]:
        return [
            args[i + 1] if i + 1 < len(args) else None
            for i, a in enumerate(args)
            if a == flag
        ]

    sidecar = [
        v for v in values("--conf") if v is None or v.startswith("write_sidecar_files")
    ]
    if (
        "--read-only" not in args
        or "--core" not in args
        or values("--library") != [":memory:"]
        or sidecar != ["write_sidecar_files=never"]
    ):
        raise UsageError("the darktable command line lost a mandatory safety flag")


def check_frame(collection: Path, frame: str) -> tuple[Path, Path, os.stat_result]:
    """Returns (collection, raw, stat). The frame must be a bare RAW file name
    directly inside the collection folder, a regular file, not a link."""
    if os.path.islink(collection):
        raise UsageError("the collection folder must not be a link")
    try:
        folder = collection.resolve(strict=True)
    except (OSError, RuntimeError) as e:
        raise UsageError("the collection folder does not exist") from e
    if not folder.is_dir():
        raise UsageError("the collection is not a folder")
    if frame in ("", ".", "..") or "/" in frame or os.sep in frame or "\0" in frame:
        raise UsageError("--frame must be a bare file name inside the collection")
    if Path(frame).suffix.lower() not in RAW_EXTENSIONS:
        raise UsageError("--frame is not a supported RAW file")
    raw = folder / frame
    try:
        names = os.listdir(folder)
        st = os.lstat(raw)
    except OSError as e:
        raise UsageError("the frame is not in the collection folder") from e
    key = unicodedata.normalize("NFC", frame).casefold()
    same = [n for n in names if unicodedata.normalize("NFC", n).casefold() == key]
    if same != [frame]:
        raise UsageError("the frame name is missing or ambiguous in the collection")
    if not stat.S_ISREG(st.st_mode):
        raise UsageError("the frame must be a regular file, not a link")
    if st.st_size > MAX_RAW_BYTES:
        raise UsageError("the frame is larger than the RAW size limit")
    return folder, raw, st


def check_output(output: Path, collection: Path, *engines: Path) -> Path:
    """The output must be a new folder in an existing parent, outside the
    collection. Nothing is created yet."""
    if output.name in ("", ".", ".."):
        raise UsageError("--output must name a new folder")
    try:
        parent = output.parent.resolve(strict=True)
    except (OSError, RuntimeError) as e:
        raise UsageError("the parent of the output folder must already exist") from e
    target = parent / output.name
    if os.path.lexists(target):
        raise UsageError("the output already exists. Choose a new folder")
    if _inside(parent, collection):
        raise UsageError("the output folder must be outside the collection folder")
    try:  # a linked parent may lead into the collection: check real ancestry too
        resolved = [engine.resolve(strict=True) for engine in engines]
    except (OSError, RuntimeError) as e:
        raise UsageError("the darktable executables could not be resolved") from e
    if any(_inside(engine, collection) for engine in (*engines, *resolved)):
        raise UsageError("the darktable executables must be outside the collection")
    return target


def _same_file(a: os.stat_result, b: os.stat_result) -> bool:
    return (a.st_dev, a.st_ino, a.st_size, a.st_mtime_ns) == (
        b.st_dev,
        b.st_ino,
        b.st_size,
        b.st_mtime_ns,
    )


def _folder_state(folder: Path) -> dict[str, tuple[int, int, int, int]]:
    """Identity, mode, size and mtime of every entry directly in folder, so a
    new, removed or rewritten sibling (e.g. an existing XMP) is noticed."""
    state = {}
    with os.scandir(folder) as entries:
        for entry in entries:
            st = entry.stat(follow_symlinks=False)
            state[entry.name] = (st.st_ino, st.st_mode, st.st_size, st.st_mtime_ns)
    return state


def copy_frame(raw: Path, before: os.stat_result, dest: Path) -> None:
    """Copy raw to dest (new file, read-only). Fails if raw is no longer the
    file that was checked, or changes while it is copied."""
    try:
        src = os.open(raw, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError as e:
        raise RenderError("the frame could not be opened") from e
    try:
        if not _same_file(os.fstat(src), before):
            raise RenderError("the frame changed before it was copied")
        out = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        remaining = before.st_size
        with os.fdopen(out, "wb") as fh:
            # Copy exactly the checked size, never more.
            while remaining:
                chunk = os.read(src, min(remaining, 1024 * 1024))
                if not chunk:
                    raise RenderError("the frame shrank while it was copied")
                fh.write(chunk)
                remaining -= len(chunk)
        if os.read(src, 1):  # probe only, never written
            raise RenderError("the frame grew while it was copied")
        if not _same_file(os.fstat(src), before):
            raise RenderError("the frame changed while it was copied")
    finally:
        os.close(src)
    os.chmod(dest, 0o400)


def check_png(data: bytes) -> None:
    """A complete PNG with valid chunk checksums, IHDR first and once, at most
    one PLTE before the IDATs, consecutive IDATs with some data, IEND last, no
    unknown critical chunk, and a size within RENDER_SIZE. Pixels are not
    decoded."""
    if len(data) > MAX_PNG_BYTES or not data.startswith(PNG_SIGNATURE):
        raise RenderError("darktable did not return a valid PNG")
    pos, first, ended = len(PNG_SIGNATURE), True, False
    idat = 0  # 0 before the IDAT run, 1 inside it, 2 after it
    palette, pixels = False, False
    while pos < len(data) and not ended:
        if pos + 12 > len(data):
            raise RenderError("darktable returned a truncated PNG")
        (length,) = struct.unpack(">I", data[pos : pos + 4])
        kind = data[pos + 4 : pos + 8]
        body = data[pos + 8 : pos + 8 + length]
        crc_end = pos + 12 + length
        if crc_end > len(data):
            raise RenderError("darktable returned a truncated PNG")
        (crc,) = struct.unpack(">I", data[crc_end - 4 : crc_end])
        if zlib.crc32(kind + body) != crc:
            raise RenderError("darktable returned a corrupt PNG")
        if first:
            if kind != b"IHDR" or length != 13:
                raise RenderError("darktable did not return a valid PNG")
            width, height = struct.unpack(">II", body[:8])
            if not (1 <= width <= RENDER_SIZE and 1 <= height <= RENDER_SIZE):
                raise RenderError("darktable returned a PNG of unexpected size")
            first = False
        elif kind == b"IHDR" or (
            kind[:1].isupper() and kind not in (b"PLTE", b"IDAT", b"IEND")
        ):
            raise RenderError("darktable returned a PNG with invalid chunks")
        if kind == b"IDAT":
            if idat == 2:
                raise RenderError("darktable returned a PNG with invalid chunks")
            idat, pixels = 1, pixels or length > 0
        elif idat == 1:
            idat = 2
        if kind == b"PLTE":
            if palette or idat:
                raise RenderError("darktable returned a PNG with invalid chunks")
            palette = True
        ended = kind == b"IEND"
        pos = crc_end
    if not ended or pos != len(data):
        raise RenderError("darktable returned a truncated PNG")
    if not pixels:
        raise RenderError("darktable returned a PNG without image data")


# ---------------------------------------------------------------------------
# One darktable process
# ---------------------------------------------------------------------------


def _limit_resources() -> None:  # pragma: no cover - runs in the child
    import resource

    for limit, value in (
        (resource.RLIMIT_CPU, CPU_LIMIT_SEC),
        (resource.RLIMIT_AS, MEMORY_LIMIT_BYTES),
        (resource.RLIMIT_FSIZE, FILE_SIZE_LIMIT_BYTES),
        (resource.RLIMIT_NOFILE, OPEN_FILES_LIMIT),
        (resource.RLIMIT_CORE, 0),
    ):
        _soft, hard = resource.getrlimit(limit)
        if hard != resource.RLIM_INFINITY:
            value = min(value, hard)
        resource.setrlimit(limit, (value, value))


class _Reader:
    """Newline-delimited JSON from a pipe, bounded in time, size and count."""

    def __init__(self, fd: int, deadline: float) -> None:
        self.fd, self.deadline = fd, deadline
        self.buf, self.total, self.count = bytearray(), 0, 0
        self.sel = selectors.DefaultSelector()
        self.sel.register(fd, selectors.EVENT_READ)

    def close(self) -> None:
        self.sel.close()

    def _line(self) -> bytes:
        while (nl := self.buf.find(b"\n")) < 0:
            if len(self.buf) > MAX_LINE_BYTES:
                raise RenderError("darktable sent an oversized response")
            remaining = self.deadline - time.monotonic()
            if remaining <= 0 or not self.sel.select(remaining):
                raise RenderError("darktable timed out")
            chunk = os.read(self.fd, 65536)
            if not chunk:
                raise RenderError("darktable exited before answering")
            self.total += len(chunk)
            if self.total > MAX_STDOUT_BYTES:
                raise RenderError("darktable sent too much output")
            self.buf += chunk
        if nl > MAX_LINE_BYTES:  # the newline may arrive with an oversized part
            raise RenderError("darktable sent an oversized response")
        line = bytes(self.buf[:nl])
        del self.buf[: nl + 1]
        return line

    def response(self, want_id: int) -> dict[str, Any]:
        """The response to request want_id. Notifications are skipped. A
        request from the server or any other message fails the run."""
        while True:
            line = self._line().strip()
            if not line:
                continue
            self.count += 1
            if self.count > MAX_MESSAGES:
                raise RenderError("darktable sent too many messages")
            try:
                msg = json.loads(line)
            except (ValueError, RecursionError) as e:
                raise RenderError("darktable sent a malformed response") from e
            if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
                raise RenderError("darktable sent a malformed response")
            if "id" not in msg and isinstance(msg.get("method"), str):
                continue  # notification, e.g. logging
            got = msg.get("id")  # strict: true or 1.0 never match 1
            if type(got) is not int or got != want_id or "method" in msg:
                raise RenderError("darktable sent an unexpected message")
            if "error" in msg or not isinstance(msg.get("result"), dict):
                raise RenderError("darktable reported an error")
            result: dict[str, Any] = msg["result"]
            return result


def _png_from(result: dict[str, Any]) -> bytes:
    """The single PNG image item of a render result."""
    if result.get("isError") not in (None, False):
        raise RenderError("darktable could not render the frame")
    content = result.get("content")
    if not isinstance(content, list):
        raise RenderError("darktable sent a malformed response")
    images = [
        item
        for item in content
        if isinstance(item, dict)
        and item.get("type") == "image"
        and item.get("mimeType") == "image/png"
    ]
    if len(images) != 1 or not isinstance(images[0].get("data"), str):
        raise RenderError("darktable did not return exactly one PNG")
    text = images[0]["data"]
    if len(text) > (MAX_PNG_BYTES // 3 + 1) * 4:
        raise RenderError("darktable returned an oversized PNG")
    try:
        data = base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError) as e:
        raise RenderError("darktable returned malformed image data") from e
    check_png(data)
    return data


def _check_init(result: dict[str, Any]) -> None:
    """The initialize answer must come from darktable-mcp with a supported
    protocol revision. Checked before the RAW's path is sent."""
    info = result.get("serverInfo")
    if not isinstance(info, dict) or info.get("name") != MCP_SERVER_NAME:
        raise RenderError("the server did not identify as darktable-mcp")
    if result.get("protocolVersion") not in SUPPORTED_PROTOCOLS:
        raise RenderError("darktable-mcp answered with an unsupported protocol")


def _message(obj: dict[str, Any]) -> bytes:
    return (json.dumps(obj, separators=(",", ":")) + "\n").encode()


def _sterile(work: Path) -> tuple[dict[str, Path], dict[str, str]]:
    """Private folders under work and a replacement environment pointing at
    them. Nothing is inherited from this process's environment."""
    dirs = {name: work / name for name in ("config", "cache", "home", "tmp", "run")}
    for d in dirs.values():
        d.mkdir(mode=0o700)
    env = {
        "PATH": "/usr/bin:/bin",
        "HOME": str(dirs["home"]),
        "XDG_CONFIG_HOME": str(dirs["home"] / ".config"),
        "XDG_CACHE_HOME": str(dirs["home"] / ".cache"),
        "XDG_DATA_HOME": str(dirs["home"] / ".local/share"),
        "XDG_RUNTIME_DIR": str(dirs["run"]),
        "TMPDIR": str(dirs["tmp"]),
        "LANG": "C.UTF-8",
        "OMP_NUM_THREADS": ENGINE_THREADS,
    }
    return dirs, env


def _spawn(
    argv: list[str], dirs: dict[str, Path], env: dict[str, str], stdin: int
) -> subprocess.Popen[bytes]:
    """One bounded process in its own session, stderr discarded."""
    return subprocess.Popen(
        argv,
        stdin=stdin,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        cwd=dirs["home"],
        env=env,
        close_fds=True,
        start_new_session=True,
        preexec_fn=_limit_resources,  # safe: this process starts no threads
    )


def _stop(proc: subprocess.Popen[bytes], grace: float) -> None:
    """Close stdin, allow grace seconds to exit, then kill the whole process
    group, so helpers it started (e.g. an AppImage mount) go too. Ctrl-C
    during the grace wait still kills and reaps the group."""
    try:
        if proc.stdin is not None:
            with contextlib.suppress(OSError):
                proc.stdin.close()
        if grace > 0:
            with contextlib.suppress(subprocess.TimeoutExpired):
                proc.wait(grace)
    finally:
        with contextlib.suppress(OSError):
            os.killpg(proc.pid, signal.SIGKILL)
        proc.wait()
        if proc.stdout is not None:
            proc.stdout.close()


def _read_to_end(fd: int, deadline: float, limit: int) -> bytes:
    """All output until end of file, bounded in time and size."""
    sel = selectors.DefaultSelector()
    sel.register(fd, selectors.EVENT_READ)
    buf = bytearray()
    try:
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not sel.select(remaining):
                raise RenderError(f"{CLI_NAME} timed out")
            chunk = os.read(fd, 65536)
            if not chunk:
                return bytes(buf)
            buf += chunk
            if len(buf) > limit:
                raise RenderError(f"{CLI_NAME} sent too much output")
    finally:
        sel.close()


def probe_cli(cli: Path, work: Path, timeout: float = PROBE_TIMEOUT_SEC) -> str:
    """Run `darktable-cli --version` with private folders under work, the same
    replaced environment and limits as a render, and return the version when
    the first line is exactly "darktable 5.8.x". The process group is always
    killed before this returns. Nothing darktable printed is ever echoed."""
    dirs, env = _sterile(work)
    deadline = time.monotonic() + timeout
    try:
        proc = _spawn([str(cli), "--version"], dirs, env, subprocess.DEVNULL)
    except OSError as e:
        raise RenderError(f"{CLI_NAME} could not be started") from e
    assert proc.stdout is not None
    try:
        out = _read_to_end(proc.stdout.fileno(), deadline, MAX_VERSION_BYTES)
        try:
            code = proc.wait(max(0.0, deadline - time.monotonic()))
        except subprocess.TimeoutExpired as e:
            raise RenderError(f"{CLI_NAME} timed out") from e
    except OSError as e:
        raise RenderError(f"{CLI_NAME} stopped unexpectedly") from e
    finally:
        _stop(proc, 0)
    if code != 0:
        raise RenderError(f"{CLI_NAME} --version failed")
    first = out.split(b"\n", 1)[0].rstrip(b"\r\t ")
    try:
        match = VERSION_LINE.fullmatch(first.decode("ascii"))
    except UnicodeDecodeError:
        match = None
    if match is None:
        raise UsageError(f"{CLI_NAME} does not report a stable darktable 5.8.x")
    return match.group(1)


def render(
    engine: Path,
    copy: Path,
    work: Path,
    stack: list[dict[str, Any]],
    timeout: float = RENDER_TIMEOUT_SEC,
) -> bytes:
    """Start one darktable-mcp process with private folders under work, check
    its initialize answer, ask it to render copy with stack, and return the
    checked PNG. The process group is always killed before this returns."""
    dirs, env = _sterile(work)
    args = [a.format(config=dirs["config"], cache=dirs["cache"]) for a in ENGINE_ARGS]
    check_engine_args(args)
    call = {
        "name": "render",
        "arguments": {
            "input": {"path": str(copy)},
            "width": RENDER_SIZE,
            "height": RENDER_SIZE,
            "stack": stack,
        },
    }
    try:
        proc = _spawn([str(engine), *args], dirs, env, subprocess.PIPE)
    except OSError as e:
        raise RenderError("darktable could not be started") from e
    assert proc.stdin is not None and proc.stdout is not None
    reader = _Reader(proc.stdout.fileno(), time.monotonic() + timeout)
    answered = False
    try:
        init = {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": {"name": "fdx", "version": "1"},
        }
        proc.stdin.write(_message({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": init}))  # fmt: skip
        proc.stdin.flush()
        _check_init(reader.response(1))  # before the copy's path is sent
        proc.stdin.write(_message({"jsonrpc": "2.0", "method": "notifications/initialized"}))  # fmt: skip
        proc.stdin.write(_message({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": call}))  # fmt: skip
        proc.stdin.flush()
        result = reader.response(2)
        answered = True
        return _png_from(result)
    except OSError as e:
        raise RenderError("darktable stopped unexpectedly") from e
    finally:
        reader.close()
        # On success give it a moment to exit on its own; always kill the group.
        _stop(proc, SHUTDOWN_SEC if answered else 0)


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------


def _write_outputs(output: Path, pngs: dict[str, bytes]) -> list[Path]:
    """Create the output folder and every file new. On any failure, remove
    what this run created."""
    try:
        output.mkdir(mode=0o700)
    except OSError as e:
        raise RenderError("the output folder could not be created") from e
    written: list[Path] = []
    try:
        for key, data in pngs.items():
            path = output / OUTPUT_NAMES[key]
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)  # fmt: skip
            written.append(path)
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
    except BaseException as e:
        try:
            for path in written:
                path.unlink(missing_ok=True)
            output.rmdir()
        except OSError:
            pass
        if isinstance(e, OSError):
            raise RenderError("the output could not be written") from e
        raise
    return written


def make_preview(
    collection: Path,
    frame: str,
    output: Path,
    engine: Path,
    cli: Path,
    plus_one_ev: bool = False,
    timeout: float = RENDER_TIMEOUT_SEC,
    probe_timeout: float = PROBE_TIMEOUT_SEC,
) -> list[Path]:
    """Check everything, probe the darktable-cli version, render in scratch,
    re-check the source, then write. Returns the written files."""
    check_engine_args(ENGINE_ARGS)
    engine, cli = check_pair(engine, cli)
    folder, raw, before = check_frame(collection, frame)
    target = check_output(output, folder, engine, cli)
    listing = _folder_state(folder)
    stacks = {"neutral": NEUTRAL_STACK}
    if plus_one_ev:
        stacks["plus1ev"] = PLUS_ONE_EV_STACK
    with tempfile.TemporaryDirectory(prefix=SCRATCH_PREFIX) as tmp:
        scratch = Path(tmp).resolve()
        if _inside(scratch, folder):
            raise UsageError("the temporary folder is inside the collection")
        if shutil.disk_usage(scratch).free < before.st_size + FREE_SPACE_MARGIN:
            raise UsageError("not enough free space for a temporary copy")
        # Version gate first: on any doubt the RAW is never even copied.
        (scratch / "probe").mkdir(mode=0o700)
        probe_cli(cli, scratch / "probe", probe_timeout)
        (scratch / "in").mkdir(mode=0o700)
        copy = scratch / "in" / ("frame" + raw.suffix.lower())
        copy_frame(raw, before, copy)
        pngs: dict[str, bytes] = {}
        for i, (key, stack) in enumerate(stacks.items()):
            work = scratch / f"run{i}"
            work.mkdir(mode=0o700)
            pngs[key] = render(engine, copy, work, stack, timeout)
        try:
            after = os.lstat(raw)
            unchanged = _same_file(after, before) and _folder_state(folder) == listing
        except OSError:
            unchanged = False
        if not unchanged:
            raise RenderError("the collection changed during the render")
    return _write_outputs(target, pngs)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m framedex.darktable_preview",
        description=(
            "Experimental. Render one RAW frame from a collected set with a "
            "darktable 5.8.x installation you trust, isolated from your "
            "darktable library and settings, into a new folder."
        ),
    )
    parser.add_argument("--collection", type=Path, required=True, help="collected-set folder")  # fmt: skip
    parser.add_argument("--frame", required=True, help="bare RAW file name inside it")
    parser.add_argument("--output", type=Path, required=True, help="new folder outside the collection")  # fmt: skip
    parser.add_argument("--darktable", type=Path, required=True, help=f"absolute path of a trusted {MCP_NAME} executable")  # fmt: skip
    parser.add_argument("--darktable-cli", type=Path, required=True, help=f"absolute path of the {CLI_NAME} in the same folder, run only as --version")  # fmt: skip
    parser.add_argument("--plus-one-ev", action="store_true", help="also render the frame at +1 EV, in a separate process")  # fmt: skip
    args = parser.parse_args(argv)
    try:
        written = make_preview(
            args.collection,
            args.frame,
            args.output,
            args.darktable,
            args.darktable_cli,
            args.plus_one_ev,
        )
    except UsageError as e:
        print(f"darktable_preview: {e}", file=sys.stderr)
        return 2
    except RenderError as e:
        print(f"darktable_preview: {e}. Nothing was written.", file=sys.stderr)
        return 1
    except OSError:
        print("darktable_preview: a file could not be read. Nothing was written.", file=sys.stderr)  # fmt: skip
        return 1
    print("Wrote " + ", ".join(p.name for p in written) + " to the output folder.")
    print("These are disposable renders, not edits. Delete the folder when done.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
