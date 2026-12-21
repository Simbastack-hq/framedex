"""Hermetic tests for framedex.darktable. Synthetic files only.

The optional browser cross-check runs the contact sheet's own script under
Node when `node` is on PATH and is skipped otherwise."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import subprocess
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from framedex import cull, darktable
from framedex.darktable import Refused

ROOT = Path(__file__).resolve().parents[1]
EXPORTED_AT = "2026-12-21T10:00:00.000Z"
FOREIGN_EDIT = b"<x:xmpmeta><!-- someone else's darktable history --></x:xmpmeta>\n"
FILES = {
    "IMG_0412.CR3": b"raw 0412 " * 50,
    "IMG_0413.CR3": b"raw 0413 " * 60,
    "IMG_0414.CR3": b"raw 0414 " * 70,
    "IMG_0520.CR3": b"raw 0520 " * 80,
    "IMG_0520.JPG": b"\xff\xd8jpeg 0520",
    "IMG_0601.NEF": b"raw 0601 " * 90,
    "IMG_0601.NEF.xmp": FOREIGN_EDIT,
    "IMG_0700.CR3": b"raw 0700 never indexed",
    "notes.txt": b"not media",
}


def _rec(
    path: str, rating: str, time: str, group: dict[str, Any] | None = None
) -> dict[str, Any]:
    rec: dict[str, Any] = {"path": path, "media_type": "image", "rating": rating}
    rec["creation_time"] = time
    if group is not None:
        rec["group"] = group
    return rec


def shoot(tmp_path: Path, absolute: bool = True) -> tuple[Path, dict[str, Any]]:
    """A synthetic card folder and the fdx-cull manifest built from its records."""
    src = tmp_path / "card" / "100CANON"
    src.mkdir(parents=True)
    for name, data in FILES.items():
        (src / name).write_bytes(data)
    p = (lambda n: f"{src}/{n}") if absolute else (lambda n: n)
    burst = {"id": "b1", "kind": "burst"}
    pair = {"id": "p1", "kind": "raw_jpeg"}
    records = [
        _rec(
            p("IMG_0412.CR3"), "keep", "2024-08-01T06:00:00", {**burst, "primary": True}
        ),
        _rec(
            p("IMG_0413.CR3"),
            "keep",
            "2024-08-01T06:00:01",
            {**burst, "primary": False},
        ),
        _rec(
            p("IMG_0414.CR3"),
            "keep",
            "2024-08-01T06:00:02",
            {**burst, "primary": False},
        ),
        _rec(
            p("IMG_0520.JPG"),
            "review",
            "2024-08-01T07:00:00",
            {**pair, "primary": True},
        ),
        _rec(
            p("IMG_0520.CR3"),
            "review",
            "2024-08-01T07:00:00",
            {**pair, "primary": False},
        ),
        _rec(p("IMG_0601.NEF"), "keep", "2024-08-01T08:00:00"),
        {"path": p("clip.MOV"), "media_type": "video"},
        {"media_type": "image"},
    ]
    return src, cull.build(records, 10)


def tree(path: Path) -> dict[str, tuple[bytes, int]]:
    """Every entry below path with its bytes and mtime, links not followed."""
    out = {}
    for root, dirs, names in os.walk(path):
        for n in dirs + names:
            full = Path(root, n)
            st = full.lstat()
            data = (
                full.read_bytes() if full.is_file() and not full.is_symlink() else b""
            )
            out[str(full.relative_to(path))] = (data, st.st_mtime_ns)
    return out


def stack_ids(doc: dict[str, Any]) -> list[str]:
    return [s["id"] for s in doc["sheet"]["photos"]]


def leader(doc: dict[str, Any], name: str) -> str:
    return next(i for i in stack_ids(doc) if i.endswith(name))


def decide(
    bound: dict[str, Any],
    picks: dict[str, str],
    flags: tuple[str, ...] = (),
    **override: Any,
) -> dict[str, Any]:
    """Version 2 decisions shaped exactly like the contact sheet's export."""
    rows = []
    for s in bound["sheet"]["photos"]:
        rows.append(
            {
                "id": s["id"],
                "media_type": "image",
                "rank": s["rank"],
                "state": "picked" if s["id"] in picks else "unpicked",
                "chosen": picks.get(s["id"], s["id"]),
                "pinned": False,
                "second_look": s["id"] in flags,
            }
        )
    doc = {
        "format": "fdx-contact-sheet-decisions",
        "version": 2,
        "manifest_sha256": darktable.fingerprint(bound),
        "demo": False,
        "exported_at": EXPORTED_AT,
        "decisions": rows,
    }
    doc.update(override)
    return doc


def raw(doc: Any) -> bytes:
    return (json.dumps(doc, indent=2) + "\n").encode()


@pytest.fixture
def bound_shoot(tmp_path: Path) -> tuple[Path, dict[str, Any]]:
    src, manifest = shoot(tmp_path)
    bound, _ = darktable.bind(manifest, str(src))
    return src, bound


# ---------------------------------------------------------------------------
# Fingerprint parity with the browser
# ---------------------------------------------------------------------------


def test_canonical_sorts_keys_by_utf16_units_like_javascript() -> None:
    # Code point order would put U+E000 first. UTF-16 puts the emoji's
    # surrogate (0xD83D) first, as Array.prototype.sort does.
    doc = {"\ue000": 1, "\U0001f600": [True, None], "a": 'x\u2028"\\\n\x01\x7f'}
    text = darktable.canonical(doc)
    assert (
        text
        == '{"a":"x\u2028\\"\\\\\\n\\u0001\x7f","\U0001f600":[true,null],"\ue000":1}'
    )
    expect = hashlib.sha256(text.encode()).hexdigest()
    assert darktable.fingerprint(doc) == expect


def test_numbers_the_browser_would_change_are_refused(tmp_path: Path) -> None:
    for body in ('{"a": 1.0}', '{"a": 9007199254740993}', '{"a": 1e2}'):
        f = tmp_path / "x.json"
        f.write_text(body)
        with pytest.raises(Refused, match="number"):
            darktable.read_json(str(f), 1000, "manifest")


@pytest.mark.skipif(shutil.which("node") is None, reason="node is optional")
def test_browser_accepts_bound_manifest_and_its_export_is_collected(
    tmp_path: Path,
) -> None:
    """End to end through the real page script: bind, validate and fingerprint
    in the browser core, export decisions there, then preview and export."""
    src, manifest = shoot(tmp_path)
    # Strings and keys whose canonical form differs between naive ports.
    manifest["sheet"]["summary"]["\ue000"] = "private use"
    manifest["sheet"]["summary"]["\U0001f600"] = "x\u2028y\x01"
    manifest["sheet"]["photos"][0]["evidence"].append('quote " slash \\ é')
    bound, _ = darktable.bind(manifest, str(src))
    bound_path = Path(
        darktable.write_bound(bound, str(tmp_path / "bound.json"), str(src))
    )
    burst, pair = leader(bound, "IMG_0412.CR3"), leader(bound, "IMG_0520.JPG")
    picks = {burst: burst.replace("0412", "0413"), pair: pair.replace(".JPG", ".CR3")}
    script = r"""
const fs = require('fs'), vm = require('vm');
const [html, manifest, picksJson] = process.argv.slice(1);
const src = /<script id="fdx-core">([\s\S]*?)<\/script>/.exec(fs.readFileSync(html, 'utf8'))[1];
const ctx = vm.createContext({ crypto: globalThis.crypto, TextEncoder });
vm.runInContext(src, ctx);
const C = ctx.FdxCore;
const data = C.parseJson(fs.readFileSync(manifest, 'utf8'));
const v = C.validateCull(data);
const picks = JSON.parse(picksJson);
C.fingerprint(data).then((sha) => {
  const state = C.initialState(v.stacks, true).map((st, i) => {
    const c = picks[v.stacks[i].id];
    return c ? { chosen: c, picked: true, pinned: false, second: false } : st;
  });
  const doc = C.buildDecisions(v.stacks, state, sha, false, '2026-12-21T10:00:00.000Z', true);
  C.parseDecisions(JSON.parse(C.serializeDecisions(doc)), v.stacks, sha, true);
  process.stdout.write(JSON.stringify({ sha, decisions: C.serializeDecisions(doc) }));
});
"""
    args = [
        str(ROOT / "tools" / "contact-sheet.html"),
        str(bound_path),
        json.dumps(picks),
    ]
    proc = subprocess.run(
        ["node", "-e", script, *args],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)
    doc, _ = darktable.read_json(
        str(bound_path), darktable.MAX_MANIFEST_BYTES, "manifest"
    )
    assert out["sha"] == darktable.fingerprint(doc)
    dec_path = tmp_path / "framedex-cull-decisions.json"
    dec_path.write_text(out["decisions"], encoding="utf-8")
    before = tree(src)
    argv = ["collect", str(bound_path), str(dec_path), "--source", str(src)]
    assert darktable.main(argv) == 0
    assert darktable.main([*argv, "--export", str(tmp_path / "dt")]) == 0
    assert sorted(os.listdir(tmp_path / "dt")) == [
        "IMG_0413.CR3",
        "IMG_0413.CR3.xmp",
        "IMG_0520.CR3",
        "IMG_0520.CR3.xmp",
        darktable.REPORT_NAME,
    ]
    assert tree(src) == before


# ---------------------------------------------------------------------------
# bind
# ---------------------------------------------------------------------------


def test_bind_records_hashes_reports_omissions_and_writes_nothing_beside_source(
    tmp_path: Path,
) -> None:
    src, manifest = shoot(tmp_path)
    before = tree(tmp_path / "card")
    original = json.loads(json.dumps(manifest))
    bound, report = darktable.bind(manifest, str(src))
    assert manifest == original  # the input manifest object is not changed
    files = bound["sheet"]["summary"][darktable.BINDING_KEY]["files"]
    assert {f["name"] for f in files.values()} == {
        "IMG_0412.CR3",
        "IMG_0413.CR3",
        "IMG_0414.CR3",
        "IMG_0520.CR3",
        "IMG_0601.NEF",
    }
    for ident, f in files.items():
        assert ident == f"{src}/{f['name']}"
        assert f["sha256"] == hashlib.sha256(FILES[f["name"]]).hexdigest()
        assert f["bytes"] == len(FILES[f["name"]])
    assert report.bound == 5 and report.not_raw == 1
    assert report.unlisted == ["IMG_0700.CR3"]
    # Everything but the binding is the original manifest, so the sheet is the same.
    del bound["sheet"]["summary"][darktable.BINDING_KEY]
    assert bound == original
    out = darktable.write_bound(manifest, str(tmp_path / "bound.json"), str(src))
    assert Path(out).parent == tmp_path.resolve()
    assert tree(tmp_path / "card") == before


def test_bind_accepts_bare_single_folder_names(tmp_path: Path) -> None:
    src, manifest = shoot(tmp_path, absolute=False)
    bound, report = darktable.bind(manifest, str(src))
    assert report.bound == 5
    assert "IMG_0413.CR3" in bound["sheet"]["summary"][darktable.BINDING_KEY]["files"]


def test_bind_matches_absolute_ids_through_a_linked_source_path(tmp_path: Path) -> None:
    src, manifest = shoot(tmp_path)
    link = tmp_path / "mounted"
    link.symlink_to(src)
    _, report = darktable.bind(manifest, str(link))  # ids use the real path
    assert report.bound == 5


def test_bind_reports_ids_in_another_folder_and_refuses_when_none_are_here(
    tmp_path: Path,
) -> None:
    src, manifest = shoot(tmp_path)
    other = tmp_path / "elsewhere"
    other.mkdir()
    with pytest.raises(Refused, match="no RAW frame on the sheet is in this folder"):
        darktable.bind(manifest, str(other))
    text = json.dumps(manifest).replace(
        f"{src}/IMG_0601.NEF", "/Volumes/OTHER/IMG_0601.NEF"
    )
    _, report = darktable.bind(json.loads(text), str(src))
    assert report.outside_source == ["/Volumes/OTHER/IMG_0601.NEF"]
    assert "IMG_0601.NEF" in report.unlisted


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda s: (s / "IMG_0413.CR3").unlink(), "missing"),
        (lambda s: (s / "img_0413.cr3").write_bytes(b"x"), "ambiguous"),
        (
            lambda s: (
                (s / "IMG_0413.CR3").unlink() or (s / "IMG_0413.cr3").write_bytes(b"x")
            ),
            "case",
        ),
        (lambda s: (s / "IMG_0413.CR3").write_bytes(b""), "empty"),
        (
            lambda s: (
                (s / "IMG_0413.CR3").unlink()
                or (s / "IMG_0413.CR3").symlink_to(s / "IMG_0414.CR3")
            ),
            "symlink",
        ),
        (
            lambda s: (s / "IMG_0413.CR3").unlink() or (s / "IMG_0413.CR3").mkdir(),
            "not a regular",
        ),
    ],
)
def test_bind_refuses_unverifiable_frames(
    tmp_path: Path, change: Any, message: str
) -> None:
    src, manifest = shoot(tmp_path)
    change(src)
    with pytest.raises(Refused, match=message):
        darktable.bind(manifest, str(src))


def test_bind_refuses_unicode_form_mismatch(tmp_path: Path) -> None:
    src = tmp_path / "src"
    src.mkdir()
    nfc = unicodedata.normalize("NFC", "Café.CR3")
    (src / unicodedata.normalize("NFD", nfc)).write_bytes(b"raw")
    manifest = cull.build([_rec(nfc, "keep", "2024-08-01T06:00:00")], 1)
    with pytest.raises(Refused, match="case or Unicode"):
        darktable.bind(manifest, str(src))


def test_bind_refuses_two_ids_naming_one_file(tmp_path: Path) -> None:
    src, manifest = shoot(tmp_path)
    manifest["gaps"].append({"id": "IMG_0413.CR3", "reason": "editor_cull"})
    manifest["input_records"] += 1
    with pytest.raises(Refused, match="two ids in the manifest name the same file"):
        darktable.bind(manifest, str(src))


def test_bind_refuses_rebinding_and_invalid_manifests(tmp_path: Path) -> None:
    src, manifest = shoot(tmp_path)
    bound, _ = darktable.bind(manifest, str(src))
    with pytest.raises(Refused, match="already bound"):
        darktable.bind(bound, str(src))
    dup = json.loads(json.dumps(manifest))
    dup["sheet"]["photos"][1]["alternates"] = [
        dup["sheet"]["photos"][0]["alternates"][0]
    ]
    with pytest.raises(Refused):
        darktable.bind(dup, str(src))
    wrong = {**manifest, "version": 2}
    with pytest.raises(Refused, match="version 1"):
        darktable.bind(wrong, str(src))
    extra = {**manifest, "binding": {}}
    with pytest.raises(Refused, match="unexpected fields"):
        darktable.bind(extra, str(src))


def test_write_bound_refuses_existing_and_in_source_targets(tmp_path: Path) -> None:
    src, manifest = shoot(tmp_path)
    bound, _ = darktable.bind(manifest, str(src))
    taken = tmp_path / "taken.json"
    taken.write_text("keep me")
    with pytest.raises(Refused, match="already exists"):
        darktable.write_bound(bound, str(taken), str(src))
    assert taken.read_text() == "keep me"
    with pytest.raises(Refused, match="outside the source"):
        darktable.write_bound(bound, str(src / "bound.json"), str(src))
    (src / "sub").mkdir()
    with pytest.raises(Refused, match="outside the source"):
        darktable.write_bound(bound, str(src / "sub" / "bound.json"), str(src))
    assert not (src / "bound.json").exists() and not os.listdir(src / "sub")


# ---------------------------------------------------------------------------
# collect: preview
# ---------------------------------------------------------------------------


def test_preview_takes_only_explicit_picks_and_writes_nothing(
    bound_shoot: tuple[Path, dict[str, Any]], tmp_path: Path
) -> None:
    src, bound = bound_shoot
    burst, pair = leader(bound, "IMG_0412.CR3"), leader(bound, "IMG_0520.JPG")
    single = leader(bound, "IMG_0601.NEF")
    dec = decide(
        bound, {burst: burst.replace("0412", "0414"), pair: pair}, flags=(single,)
    )
    before = tree(tmp_path)
    result = darktable.plan(bound, dec, raw(dec), str(src))
    assert [p.name for p in result.picks] == ["IMG_0414.CR3"]  # the swapped alternate
    assert result.picked == 2 and result.swapped == 1
    assert result.flagged_not_picked == 1  # a flag is not a pick
    assert result.omitted == [{"stack": pair, "chosen": pair, "reason": "not_raw"}]
    assert result.verified_bytes
    assert tree(tmp_path) == before


def test_preview_lists_source_sidecars_that_stay_in_place(
    bound_shoot: tuple[Path, dict[str, Any]],
) -> None:
    src, bound = bound_shoot
    single = leader(bound, "IMG_0601.NEF")
    dec = decide(bound, {single: single})
    assert darktable.plan(bound, dec, raw(dec), str(src)).source_sidecars == [
        "IMG_0601.NEF"
    ]


@pytest.mark.parametrize(
    ("override", "message"),
    [
        ({"demo": True}, "demo"),
        ({"version": 1}, "version 2"),
        ({"manifest_sha256": "0" * 64}, "different or changed manifest"),
        ({"extra": 1}, "unexpected fields"),
        ({"format": "other"}, "not a decisions file"),
    ],
)
def test_collect_refuses_foreign_stale_or_demo_decisions(
    bound_shoot: tuple[Path, dict[str, Any]], override: dict[str, Any], message: str
) -> None:
    src, bound = bound_shoot
    burst = leader(bound, "IMG_0412.CR3")
    dec = decide(bound, {burst: burst}, **override)
    with pytest.raises(Refused, match=message):
        darktable.plan(bound, dec, raw(dec), str(src))


def test_collect_refuses_decisions_for_the_unbound_manifest(tmp_path: Path) -> None:
    src, manifest = shoot(tmp_path)
    bound, _ = darktable.bind(manifest, str(src))
    burst = leader(bound, "IMG_0412.CR3")
    stale = decide(manifest, {burst: burst})  # reviewed before binding
    with pytest.raises(Refused, match="different or changed manifest"):
        darktable.plan(bound, stale, raw(stale), str(src))
    with pytest.raises(Refused, match="not bound"):
        darktable.plan(manifest, stale, raw(stale), str(src))


def test_collect_refuses_swaps_outside_the_stack_and_broken_rows(
    bound_shoot: tuple[Path, dict[str, Any]],
) -> None:
    src, bound = bound_shoot
    burst, single = leader(bound, "IMG_0412.CR3"), leader(bound, "IMG_0601.NEF")
    cases = []
    outside = decide(bound, {burst: single})
    cases.append((outside, "outside its stack"))
    repeated = decide(bound, {})
    repeated["decisions"][1] = dict(repeated["decisions"][0])
    cases.append((repeated, "unknown or repeated"))
    missing = decide(bound, {})
    missing["decisions"].pop()
    cases.append((missing, "cover this manifest exactly"))
    pinned = decide(bound, {})
    pinned["decisions"][0]["pinned"] = True
    cases.append((pinned, "invalid pin"))
    rank = decide(bound, {})
    rank["decisions"][0]["rank"] = True
    cases.append((rank, "does not match"))
    for dec, message in cases:
        dec["manifest_sha256"] = darktable.fingerprint(bound)
        with pytest.raises(Refused, match=message):
            darktable.plan(bound, dec, raw(dec), str(src))


def test_collect_refuses_a_tampered_binding(
    bound_shoot: tuple[Path, dict[str, Any]],
) -> None:
    src, bound = bound_shoot
    files = bound["sheet"]["summary"][darktable.BINDING_KEY]["files"]
    a, b = sorted(files)[:2]
    files[a]["name"], files[b]["name"] = (
        files[b]["name"],
        files[a]["name"],
    )  # swapped names
    burst = leader(bound, "IMG_0412.CR3")
    dec = decide(bound, {burst: burst})  # even with a matching fingerprint
    with pytest.raises(Refused, match="binding in this manifest is malformed"):
        darktable.plan(bound, dec, raw(dec), str(src))


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (
            lambda s: (s / "IMG_0413.CR3").write_bytes(
                b"X" + FILES["IMG_0413.CR3"][1:]
            ),
            "changed content",
        ),
        (lambda s: (s / "IMG_0413.CR3").write_bytes(b"short"), "changed size"),
        (lambda s: (s / "IMG_0413.CR3").unlink(), "missing"),
        (lambda s: (s / "img_0413.CR3").write_bytes(b"new"), "ambiguous"),
    ],
)
def test_collect_refuses_changed_or_conflicting_sources(
    bound_shoot: tuple[Path, dict[str, Any]], change: Any, message: str
) -> None:
    src, bound = bound_shoot
    burst = leader(bound, "IMG_0412.CR3")
    dec = decide(bound, {burst: burst.replace("0412", "0413")})
    change(src)
    with pytest.raises(Refused, match=message):
        darktable.plan(bound, dec, raw(dec), str(src))


def test_collect_finds_the_moved_drive_by_hash_and_refuses_a_lookalike(
    bound_shoot: tuple[Path, dict[str, Any]], tmp_path: Path
) -> None:
    src, bound = bound_shoot
    burst = leader(bound, "IMG_0412.CR3")
    dec = decide(bound, {burst: burst})
    moved = tmp_path / "Volumes" / "SSD-renamed"
    shutil.copytree(src, moved.parent / "x")
    (moved.parent / "x").rename(moved)
    assert len(darktable.plan(bound, dec, raw(dec), str(moved)).picks) == 1
    lookalike = tmp_path / "lookalike"
    lookalike.mkdir()
    (lookalike / "IMG_0412.CR3").write_bytes(b"R" * len(FILES["IMG_0412.CR3"]))
    with pytest.raises(Refused, match="another drive"):
        darktable.plan(bound, dec, raw(dec), str(lookalike))


# ---------------------------------------------------------------------------
# collect --export
# ---------------------------------------------------------------------------


def _export(
    src: Path,
    bound: dict[str, Any],
    out: Path,
    picks: dict[str, str],
    budget: int = 10**9,
) -> dict[str, Any]:
    dec = decide(bound, picks)
    result = darktable.plan(bound, dec, raw(dec), str(src), verify_bytes=False)
    return darktable.export(result, str(src), str(out), budget)


def test_export_writes_only_picked_raws_xmps_and_report(
    bound_shoot: tuple[Path, dict[str, Any]], tmp_path: Path
) -> None:
    src, bound = bound_shoot
    before = tree(src)
    burst, single = leader(bound, "IMG_0412.CR3"), leader(bound, "IMG_0601.NEF")
    out = tmp_path / "dt-select"
    report = _export(
        src, bound, out, {burst: burst.replace("0412", "0413"), single: single}
    )
    assert sorted(os.listdir(out)) == [
        "IMG_0413.CR3",
        "IMG_0413.CR3.xmp",
        "IMG_0601.NEF",
        "IMG_0601.NEF.xmp",
        darktable.REPORT_NAME,
    ]
    assert (out / "IMG_0413.CR3").read_bytes() == FILES["IMG_0413.CR3"]
    assert (out / "IMG_0413.CR3").stat().st_mtime_ns == (
        src / "IMG_0413.CR3"
    ).stat().st_mtime_ns
    xmp = (out / "IMG_0601.NEF.xmp").read_text()
    assert 'xmp:Rating="3"' in xmp and "<rdf:li>framedex-picked</rdf:li>" in xmp
    assert "keep" not in xmp and "review" not in xmp  # no model rating carried
    assert (src / "IMG_0601.NEF.xmp").read_bytes() == FOREIGN_EDIT
    written = json.loads((out / darktable.REPORT_NAME).read_text())
    assert written == report
    assert [f["id"] for f in written["files"]] == [
        burst.replace("0412", "0413"),
        single,
    ]
    assert written["files"][0]["stack"] == burst
    assert written["source_sidecars_not_copied"] == ["IMG_0601.NEF"]
    assert tree(src) == before


def test_export_refuses_existing_in_source_over_budget_and_low_space(
    bound_shoot: tuple[Path, dict[str, Any]],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    src, bound = bound_shoot
    burst = leader(bound, "IMG_0412.CR3")
    picks = {burst: burst}
    existing = tmp_path / "existing"
    existing.mkdir()
    (existing / "IMG_0412.CR3").write_bytes(b"user file")
    with pytest.raises(Refused, match="already exists"):
        _export(src, bound, existing, picks)
    assert (existing / "IMG_0412.CR3").read_bytes() == b"user file"
    with pytest.raises(Refused, match="outside the source"):
        _export(src, bound, src / "dt", picks)
    with pytest.raises(Refused, match="over the budget"):
        _export(src, bound, tmp_path / "small", picks, budget=100)
    usage = shutil.disk_usage(tmp_path)
    monkeypatch.setattr(
        shutil,
        "disk_usage",
        lambda _: usage._replace(free=darktable.FREE_RESERVE_BYTES),
    )
    with pytest.raises(Refused, match="free space"):
        _export(src, bound, tmp_path / "full", picks)
    assert not (tmp_path / "small").exists() and not (tmp_path / "full").exists()
    assert sorted(os.listdir(src)) == sorted(FILES)


def test_export_refuses_when_nothing_is_picked(
    bound_shoot: tuple[Path, dict[str, Any]], tmp_path: Path
) -> None:
    src, bound = bound_shoot
    pair = leader(bound, "IMG_0520.JPG")
    with pytest.raises(Refused, match="nothing to collect"):
        _export(src, bound, tmp_path / "none", {pair: pair})  # a JPEG lends no RAW
    assert not (tmp_path / "none").exists()


@pytest.mark.parametrize("failure", [KeyboardInterrupt, OSError])
def test_interrupted_or_failed_export_removes_what_it_created(
    bound_shoot: tuple[Path, dict[str, Any]],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    failure: type[BaseException],
) -> None:
    src, bound = bound_shoot
    before = tree(src)
    burst, single = leader(bound, "IMG_0412.CR3"), leader(bound, "IMG_0601.NEF")
    real = darktable._copy_verified
    calls = []

    def flaky(*args: Any) -> None:
        calls.append(1)
        if len(calls) == 2:
            raise failure("stop")
        real(*args)

    monkeypatch.setattr(darktable, "_copy_verified", flaky)
    out = tmp_path / "dt"
    expect = KeyboardInterrupt if failure is KeyboardInterrupt else Refused
    with pytest.raises(expect):
        _export(src, bound, out, {burst: burst, single: single})
    assert not out.exists()
    assert tree(src) == before


def test_export_removes_a_copy_whose_bytes_change_midway(
    bound_shoot: tuple[Path, dict[str, Any]],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    src, bound = bound_shoot
    burst = leader(bound, "IMG_0412.CR3")
    dec = decide(bound, {burst: burst})
    result = darktable.plan(bound, dec, raw(dec), str(src), verify_bytes=False)
    data = FILES["IMG_0412.CR3"]
    (src / "IMG_0412.CR3").write_bytes(data[:-1] + b"!")  # same size, other bytes
    with pytest.raises(Refused, match=r"does not match its bound hash\. .*removed"):
        darktable.export(result, str(src), str(tmp_path / "dt"), 10**9)
    assert not (tmp_path / "dt").exists()


def _folder_bytes(path: Path) -> int:
    return sum((path / n).lstat().st_size for n in os.listdir(path))


def test_preview_total_is_the_exact_export_total_at_the_budget_boundary(
    bound_shoot: tuple[Path, dict[str, Any]],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The preview's "fits" counts the report too, and a later export with
    another timestamp writes exactly the bytes the preview counted."""
    src, bound = bound_shoot
    burst, single = leader(bound, "IMG_0412.CR3"), leader(bound, "IMG_0601.NEF")
    dec = decide(bound, {burst: burst, single: single})
    early = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
    late = datetime(9999, 12, 31, 23, 59, 59, 999999, tzinfo=timezone.utc)
    monkeypatch.setattr(darktable, "_utc_now", lambda: early)
    preview = darktable.plan(bound, dec, raw(dec), str(src))
    need = preview.total_bytes
    copies = sum(p.bytes for p in preview.picks) + 2 * len(darktable.PICK_XMP)
    assert need == copies + len(preview.report_bytes())  # the marker is empty
    # Between the old copies-only figure and the true total: never "fits".
    assert "OVER BUDGET" in darktable.format_plan(preview, copies, None)
    assert "OVER BUDGET" in darktable.format_plan(preview, need - 1, None)
    assert "fits" in darktable.format_plan(preview, need, None)
    monkeypatch.setattr(darktable, "_utc_now", lambda: late)
    picks, out = {burst: burst, single: single}, tmp_path / "dt"
    assert copies < need
    for budget in (copies, (copies + need) // 2, need - 1):
        with pytest.raises(Refused, match="over the budget"):
            _export(src, bound, out, picks, budget)
        assert not out.exists()
    _export(src, bound, out, picks, need)
    assert _folder_bytes(out) == need
    assert len((out / darktable.REPORT_NAME).read_bytes()) == len(
        preview.report_bytes()
    )


def test_report_timestamp_has_one_width() -> None:
    zone = timezone(timedelta(hours=-11))
    for when in (
        datetime(1, 1, 1, tzinfo=timezone.utc),
        datetime(2026, 12, 21, 10, 0, 0, 1, tzinfo=timezone.utc),
        datetime(9999, 12, 31, 12, 0, 0, tzinfo=zone),
    ):
        stamp = darktable.timestamp(when)
        assert len(stamp) == 25 and stamp.endswith("+00:00")


@pytest.mark.parametrize("mask", [0o000, 0o002, 0o277])
def test_everything_written_is_private_whatever_the_umask(
    bound_shoot: tuple[Path, dict[str, Any]], tmp_path: Path, mask: int
) -> None:
    src, bound = bound_shoot
    burst, single = leader(bound, "IMG_0412.CR3"), leader(bound, "IMG_0601.NEF")
    old = os.umask(mask)
    try:
        out = Path(darktable.write_bound(bound, str(tmp_path / "b.json"), str(src)))
        _export(src, bound, tmp_path / "dt", {burst: burst, single: single})
    finally:
        os.umask(old)
    assert stat.S_IMODE(out.stat().st_mode) == 0o600
    assert stat.S_IMODE((tmp_path / "dt").stat().st_mode) == 0o700
    names = os.listdir(tmp_path / "dt")
    assert len(names) == 5  # two RAWs, two XMPs, the report
    for n in names:
        assert stat.S_IMODE((tmp_path / "dt" / n).stat().st_mode) == 0o600


def _grow_on_first_read(
    monkeypatch: pytest.MonkeyPatch, target: Path
) -> tuple[list[int], list[int]]:
    """Append to target after its first chunk is read. Returns the bytes read
    from it and the largest size of any file written meanwhile."""
    monkeypatch.setattr(darktable, "CHUNK", 64)
    ino, real_read, real_write = target.stat().st_ino, os.read, os.write
    read: list[int] = []
    largest: list[int] = [0]

    def read_and_grow(fd: int, n: int) -> bytes:
        data = real_read(fd, n)
        if os.fstat(fd).st_ino == ino:
            if not read:
                with open(target, "ab") as fh:
                    fh.write(b"GROWN" * 10_000)
            read.append(len(data))
        return data

    def write(fd: int, data: Any) -> int:
        n = real_write(fd, data)
        largest[0] = max(largest[0], os.fstat(fd).st_size)
        return n

    monkeypatch.setattr(os, "read", read_and_grow)
    monkeypatch.setattr(os, "write", write)
    return read, largest


def test_hash_stops_at_the_listed_size_when_the_source_grows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src, manifest = shoot(tmp_path)
    size = len(FILES["IMG_0413.CR3"])
    read, _ = _grow_on_first_read(monkeypatch, src / "IMG_0413.CR3")
    with pytest.raises(Refused, match=r"IMG_0413\.CR3 changed while it was being read"):
        darktable.bind(manifest, str(src))
    assert sum(read) <= size + 1  # the bound size plus a one-byte probe


def test_copy_never_writes_past_the_bound_size_when_the_source_grows(
    bound_shoot: tuple[Path, dict[str, Any]],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    src, bound = bound_shoot
    burst = leader(bound, "IMG_0412.CR3")
    dec = decide(bound, {burst: burst})
    result = darktable.plan(bound, dec, raw(dec), str(src), verify_bytes=False)
    size = len(FILES["IMG_0412.CR3"])
    read, largest = _grow_on_first_read(monkeypatch, src / "IMG_0412.CR3")
    with pytest.raises(Refused, match=r"changed while it was being read\. .*removed"):
        darktable.export(result, str(src), str(tmp_path / "dt"), 10**9)
    assert sum(read) <= size + 1
    assert 0 < largest[0] <= size  # the copy stopped at the bound size
    assert not (tmp_path / "dt").exists()


def test_export_refuses_a_case_twin_added_after_the_plan(
    bound_shoot: tuple[Path, dict[str, Any]],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    src, bound = bound_shoot
    twin: str = os.path.join(str(src), "img_0412.cr3")
    if os.path.exists(twin):
        pytest.skip("this file system folds case")
    burst: str = leader(bound, "IMG_0412.CR3")
    dec: dict[str, Any] = decide(bound, {burst: burst})
    result: darktable.Plan = darktable.plan(
        bound, dec, raw(dec), str(src), verify_bytes=False
    )
    before: dict[str, tuple[bytes, int]] = tree(src)
    out: Path = tmp_path / "dt"
    real: Any = darktable._copy_verified
    peak: list[int] = [0]

    def copy_then_add_twin(*args: Any) -> None:
        real(*args)
        peak[0] = max(peak[0], _folder_bytes(out))
        fd: int = os.open(twin, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        os.close(fd)

    monkeypatch.setattr(darktable, "_copy_verified", copy_then_add_twin)
    refusal: str = r"changed during the export \(ambiguous.*removed"
    with pytest.raises(Refused, match=refusal):
        darktable.export(result, str(src), str(out), 10**9)
    assert not out.exists()
    assert 0 < peak[0] <= result.total_bytes
    os.unlink(twin)
    assert tree(src) == before  # the originals were only read


def test_export_refuses_a_source_name_replaced_while_it_is_copied(
    bound_shoot: tuple[Path, dict[str, Any]],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    src, bound = bound_shoot
    burst: str = leader(bound, "IMG_0412.CR3")
    dec: dict[str, Any] = decide(bound, {burst: burst})
    result: darktable.Plan = darktable.plan(
        bound, dec, raw(dec), str(src), verify_bytes=False
    )
    target: str = os.path.join(str(src), "IMG_0412.CR3")
    stand_in: str = os.path.join(str(tmp_path), "stand-in")
    fd: int = os.open(stand_in, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    assert os.write(fd, FILES["IMG_0412.CR3"]) == len(FILES["IMG_0412.CR3"])
    os.close(fd)
    ino: int = os.stat(target).st_ino
    real_read: Any = os.read
    swapped: list[bool] = []

    def read_and_swap(rfd: int, n: int) -> bytes:
        data: bytes = real_read(rfd, n)
        if not swapped and os.fstat(rfd).st_ino == ino:
            os.rename(stand_in, target)  # same bytes, another file, mid-copy
            swapped.append(True)
        return data

    monkeypatch.setattr(os, "read", read_and_swap)
    out: Path = tmp_path / "dt"
    refusal: str = r"changed during the export \(names another.*removed"
    with pytest.raises(Refused, match=refusal):
        darktable.export(result, str(src), str(out), 10**9)
    assert swapped and not out.exists()
    assert sorted(os.listdir(src)) == sorted(FILES)
    for name, data in FILES.items():
        assert (src / name).read_bytes() == data


def _dotdot_after_link(tmp_path: Path, src: Path) -> Path:
    """tmp/a/link points into the card, so tmp/a/link/.. means the card to
    the kernel but tmp/a to anyone reading the path."""
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "link").symlink_to(src)
    return tmp_path / "a" / "link" / ".."


def test_paths_where_dotdot_follows_a_link_are_refused(
    bound_shoot: tuple[Path, dict[str, Any]], tmp_path: Path
) -> None:
    src, bound = bound_shoot
    before = tree(tmp_path / "card")
    tricky = _dotdot_after_link(tmp_path, src)
    burst = leader(bound, "IMG_0412.CR3")
    dec = decide(bound, {burst: burst})
    # The kernel reads tricky/100CANON as the source, the eye reads a/100CANON.
    (tmp_path / "a" / "100CANON").mkdir()
    with pytest.raises(Refused, match="ambiguous"):
        darktable.plan(bound, dec, raw(dec), f"{tricky}/100CANON")
    with pytest.raises(Refused, match="ambiguous"):
        darktable.write_bound(bound, f"{tricky}/bound.json", str(src))
    with pytest.raises(Refused, match="ambiguous"):
        _export(src, bound, Path(f"{tricky}/dt"), {burst: burst})
    assert tree(tmp_path / "card") == before
    assert sorted(os.listdir(tmp_path / "a")) == ["100CANON", "link"]
    assert not os.listdir(tmp_path / "a" / "100CANON")


def test_plain_dotdot_is_accepted_and_bare_dotdot_names_are_refused(
    bound_shoot: tuple[Path, dict[str, Any]], tmp_path: Path
) -> None:
    src, bound = bound_shoot
    (tmp_path / "x").mkdir()
    out = darktable.write_bound(bound, f"{tmp_path}/x/../b.json", str(src))
    assert out == str(tmp_path.resolve() / "b.json")
    burst = leader(bound, "IMG_0412.CR3")
    dec = decide(bound, {burst: burst})
    assert darktable.plan(bound, dec, raw(dec), f"{src}/../100CANON").picks
    for bad in (f"{tmp_path}/x/..", f"{tmp_path}/x/.", "/"):
        with pytest.raises(Refused, match="must name a new path"):
            darktable.write_bound(bound, bad, str(src))


# ---------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------


def test_cli_end_to_end_with_preview_by_default(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    src, manifest = shoot(tmp_path)
    (tmp_path / "shoot.json").write_text(json.dumps(manifest))
    bound_path = tmp_path / "bound.json"
    argv = [
        "bind",
        str(tmp_path / "shoot.json"),
        "--source",
        str(src),
        "--out",
        str(bound_path),
    ]
    assert darktable.main(argv) == 0
    assert "bound 5 RAW frame(s)" in capsys.readouterr().out
    assert darktable.main(argv) == 2  # never overwrites
    assert "already exists" in capsys.readouterr().err
    bound = json.loads(bound_path.read_text())
    burst = leader(bound, "IMG_0412.CR3")
    (tmp_path / "d.json").write_bytes(raw(decide(bound, {burst: burst})))
    collect = [
        "collect",
        str(bound_path),
        str(tmp_path / "d.json"),
        "--source",
        str(src),
    ]
    assert darktable.main(collect) == 0
    out = capsys.readouterr().out
    assert "RAW files to collect: 1" in out and "preview only" in out
    assert sorted(os.listdir(tmp_path)) == [
        "bound.json",
        "card",
        "d.json",
        "shoot.json",
    ]
    assert (
        darktable.main([*collect, "--export", str(tmp_path / "dt"), "--max-mib", "1"])
        == 0
    )
    assert "exported to" in capsys.readouterr().out
    assert darktable.main([*collect, "--export", str(tmp_path / "dt")]) == 2
    assert "already exists" in capsys.readouterr().err


def test_cli_refusals_do_not_repeat_file_contents(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text('{"secret": 1, "secret": 2}')
    src = tmp_path / "src"
    src.mkdir()
    code = darktable.main(
        ["bind", str(bad), "--source", str(src), "--out", str(tmp_path / "o")]
    )
    assert code == 2
    err = capsys.readouterr().err
    assert "repeated object key" in err and "secret" not in err
    assert not (tmp_path / "o").exists()


def test_raw_extensions_match_the_indexer() -> None:
    images = pytest.importorskip("framedex.images")
    assert frozenset(images.RAW_EXTENSIONS) == darktable.RAW_EXTENSIONS
