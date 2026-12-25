"""Tests for framedex.photo_vision. Hermetic: http.client.HTTPConnection is
replaced by a scripted fake, so no socket is ever opened."""

from __future__ import annotations

import base64
import copy
import io
import json
from typing import Any

import pytest

from framedex import photo_vision
from framedex.photo_vision import VisionError, refine

MODEL = "local-vision"


def _jpeg(tag: str, extra: bytes = b"") -> bytes:
    """Segment-faithful stand-in: SOI, JFIF, optional segment, SOS, data, EOI."""
    jfif = b"\xff\xe0\x00\x10JFIF\x00" + bytes(9)
    return b"\xff\xd8" + jfif + extra + b"\xff\xda\x00\x02" + tag.encode() + b"\xff\xd9"


def _ranked(count: int) -> list[dict[str, Any]]:
    return [
        {
            "id": f"secret-id-{n}",
            "reason": f"secret-reason-{n}",
            "scene": f"secret-scene-{n}",
            "sharpness": 100.0 - n,
        }
        for n in range(1, count + 1)
    ]


def _previews(ranked: list[dict[str, Any]]) -> dict[str, bytes]:
    return {f["id"]: _jpeg(f"pixels-{n}") for n, f in enumerate(ranked, 1)}


def _answer(*order: int) -> str:
    return json.dumps({"ranking": [{"image": n, "why": f"note {n}"} for n in order]})


def _reply(content: Any, **changes: Any) -> dict[str, Any]:
    message = {"role": "assistant", "content": content, "tool_calls": []}
    message.update(changes.pop("message", {}))
    choice = {"index": 0, "finish_reason": "stop", "message": message}
    choice.update(changes.pop("choice", {}))
    return {"model": MODEL, "choices": [choice], **changes}


class FakeServer:
    """Hands out scripted replies: an exception, (status, bytes) or a dict."""

    def __init__(self) -> None:
        self.replies: list[Any] = []
        self.requests: list[dict[str, Any]] = []
        self.targets: list[tuple[str, int, str, str]] = []
        self.headers: list[dict[str, str]] = []
        self.closed = 0

    def __call__(self, host: str, port: int, timeout: float) -> Any:
        server = self
        reply = self.replies[len(self.requests)]

        class Connection:
            def request(
                self, method: str, path: str, body: bytes, headers: dict[str, str]
            ) -> None:
                server.targets.append((host, port, method, path))
                server.headers.append(headers)
                server.requests.append(json.loads(body))
                if isinstance(reply, Exception):
                    raise reply

            def getresponse(self) -> Any:
                status, raw = (
                    reply
                    if isinstance(reply, tuple)
                    else (200, json.dumps(reply).encode())
                )
                stream = io.BytesIO(raw)
                stream.status = status  # type: ignore[attr-defined]
                return stream

            def close(self) -> None:
                server.closed += 1

        return Connection()


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> FakeServer:
    fake = FakeServer()
    monkeypatch.setattr("http.client.HTTPConnection", fake)
    return fake


def _images(request: dict[str, Any]) -> list[bytes]:
    parts = request["messages"][0]["content"]
    urls = [p["image_url"]["url"] for p in parts if p["type"] == "image_url"]
    return [base64.b64decode(u.removeprefix("data:image/jpeg;base64,")) for u in urls]


def _text(request: dict[str, Any]) -> str:
    parts = request["messages"][0]["content"]
    return "\n".join(p["text"] for p in parts if p["type"] == "text")


def test_second_answer_promotes_a_frame_across_the_cutoff(server: FakeServer) -> None:
    ranked = _ranked(10)
    ranked[9]["scene"] = "unreadable-0001"
    before = copy.deepcopy(ranked)
    previews = {**_previews(ranked), "secret-id-10": b"broken"}
    # Frames 2 to 9 are compared. Frame 9, image 8, is the only readable one
    # past the cutoff.
    server.replies = [
        _reply(_answer(2, 1, 3, 4, 5, 6, 7, 8)),
        _reply(_answer(8, 1, 2, 3, 4, 5, 6, 7)),
    ]

    result = refine(previews, ranked, 8, model=MODEL)

    assert ranked == before
    stripped = [{k: v for k, v in f.items() if k != "vision"} for f in result]
    assert stripped == [before[i] for i in (0, 8, 1, 2, 3, 4, 5, 6, 7, 9)]
    assert result[1]["vision"] == {
        "model": MODEL,
        "compared": 8,
        "baseline_rank": 9,
        "note": "note 8",
    }
    assert [f["vision"] is not None for f in result] == [False] + [True] * 8 + [False]


@pytest.mark.parametrize(
    ("count", "budget", "first", "last"),
    [(10, 1, 1, 8), (30, 20, 17, 24), (3, 2, 1, 3)],
)
def test_window_spans_the_cutoff_and_leaves_the_rest_alone(
    server: FakeServer, count: int, budget: int, first: int, last: int
) -> None:
    ranked = _ranked(count)
    previews = _previews(ranked)
    reverse = _reply(_answer(*range(last - first + 1, 0, -1)))
    server.replies = [reverse, reverse]

    result = refine(previews, ranked, budget, model=MODEL)

    window = list(previews.values())[first - 1 : last]
    assert [_images(r) for r in server.requests] == [window, window]
    swapped = [*range(last, first - 1, -1)]
    order = [*range(1, first), *swapped, *range(last + 1, count + 1)]
    assert [f["id"] for f in result] == [f"secret-id-{n}" for n in order]
    assert [f["vision"]["baseline_rank"] for f in result if f["vision"]] == swapped


def test_requests_are_local_fresh_and_carry_only_pictures(server: FakeServer) -> None:
    ranked = _ranked(2)
    previews = _previews(ranked)
    server.replies = [_reply(_answer(2, 1)), _reply(_answer(1, 2))]

    refine(previews, ranked, 2, model=MODEL, port=9000)

    assert server.targets == [("127.0.0.1", 9000, "POST", "/v1/chat/completions")] * 2
    assert server.headers == [{"Content-Type": "application/json"}] * 2
    assert server.closed == 2
    first, second = server.requests
    for request in (first, second):
        assert {k: v for k, v in request.items() if k != "messages"} == {
            "model": MODEL,
            "response_format": {"type": "json_object"},
            "reasoning_effort": "high",
            "max_tokens": 8192,
            "stream": False,
        }
        assert [m["role"] for m in request["messages"]] == ["user"]
        assert _images(request) == list(previews.values())
        assert "secret" not in json.dumps(request)
    assert _answer(2, 1) in _text(second)
    assert "note 1" not in _text(first)


def test_window_is_capped_and_skips_frames_without_preview(server: FakeServer) -> None:
    ranked = _ranked(12)
    previews = _previews(ranked)
    del previews["secret-id-2"]
    reverse = _answer(*range(8, 0, -1))
    server.replies = [_reply(reverse), _reply(reverse)]

    result = refine(previews, ranked, 50, model=MODEL)

    assert [len(_images(r)) for r in server.requests] == [8, 8]
    order = [int(f["id"].rsplit("-", 1)[1]) for f in result]
    assert order == [9, 2, 8, 7, 6, 5, 4, 3, 1, 10, 11, 12]
    assert [n for n, f in zip(order, result, strict=True) if not f["vision"]] == [
        2,
        10,
        11,
        12,
    ]


GOOD = _answer(1, 2)


@pytest.mark.parametrize(
    ("reply", "message"),
    [
        (ConnectionRefusedError(), "Is the local model server running"),
        (TimeoutError(), "no complete reply"),
        ((302, b""), "HTTP 302"),
        ((500, b"boom"), "HTTP 500"),
        ((200, b"<html>"), "not valid JSON"),
        ((200, b"[]"), "not a JSON object"),
        (_reply(GOOD, model="other"), "'other' answered"),
        (_reply(GOOD, choices=[]), "exactly one answer"),
        (_reply(GOOD, choices=["x"]), "did not finish"),
        (_reply(GOOD, choice={"finish_reason": "length"}), "did not finish"),
        (_reply(None), "no text"),
        (_reply(GOOD, message={"tool_calls": [{"id": "1"}]}), "call a tool"),
        (_reply("```json\n" + GOOD + "\n```"), "not valid JSON"),
        (_reply(GOOD.replace('"image": 2', '"image": 1, "image": 2')), "repeats a"),
        (_reply(json.dumps({"order": [1, 2]})), "rank exactly 2"),
        (_reply(_answer(1)), "rank exactly 2"),
        (_reply(_answer(1, 1)), "repeats, skips or invents"),
        (_reply(_answer(1, 3)), "repeats, skips or invents"),
        (_reply(GOOD.replace('"note 2"', '" "')), "lacks a photo number or a reason"),
        (_reply(GOOD.replace('"image": 1', '"image": true')), "lacks a photo number"),
    ],
)
@pytest.mark.parametrize("failing_pass", ["first", "second"])
def test_any_bad_reply_is_an_explicit_error_without_retry(
    server: FakeServer, reply: Any, message: str, failing_pass: str
) -> None:
    ranked = _ranked(2)
    good = [_reply(GOOD)] if failing_pass == "second" else []
    server.replies = [*good, reply, _reply(GOOD)]

    with pytest.raises(VisionError, match=message) as error:
        refine(_previews(ranked), ranked, 2, model=MODEL)

    assert f"on the {failing_pass} pass" in str(error.value)
    assert len(server.requests) == server.closed == len(good) + 1


@pytest.mark.parametrize(
    ("limit", "value", "message"),
    [("TIMEOUT_SEC", -1, "no complete reply"), ("MAX_RESPONSE_BYTES", 5, "too large")],
)
def test_slow_or_endless_replies_are_cut_off(
    server: FakeServer,
    monkeypatch: pytest.MonkeyPatch,
    limit: str,
    value: int,
    message: str,
) -> None:
    monkeypatch.setattr(photo_vision, limit, value)
    ranked = _ranked(2)
    server.replies = [_reply(GOOD)]
    with pytest.raises(VisionError, match=message):
        refine(_previews(ranked), ranked, 2, model=MODEL)


def test_notes_are_single_line_and_bounded(server: FakeServer) -> None:
    ranked = _ranked(2)
    messy = GOOD.replace("note 1", "a\\n\\u001b[31m b" + "x" * 500)
    server.replies = [_reply(messy), _reply(messy)]
    note = refine(_previews(ranked), ranked, 2, model=MODEL)[0]["vision"]["note"]
    assert note.startswith("a [31m bx")
    assert len(note) == photo_vision.MAX_NOTE_CHARS


@pytest.mark.parametrize(
    "change",
    [
        {"budget": 0},
        {"port": 0},
        {"model": " "},
        {"ranked": [*_ranked(2), *_ranked(1)]},
        {"previews": {}},
        {"previews": _previews(_ranked(1))},
        {"previews": {**_previews(_ranked(2)), "stranger": _jpeg("x")}},
        {"previews": {**_previews(_ranked(2)), "secret-id-2": b"\x89PNG"}},
        {
            "previews": {
                **_previews(_ranked(2)),
                "secret-id-2": _jpeg("x", b"\xff\xe1\x00\x08Exif\x00\x00"),
            }
        },
    ],
)
def test_bad_input_is_refused_before_any_request(
    server: FakeServer, change: dict[str, Any]
) -> None:
    ranked = _ranked(2)
    args: dict[str, Any] = {
        "previews": _previews(ranked),
        "ranked": ranked,
        "budget": 2,
        "model": MODEL,
        **change,
    }
    with pytest.raises(VisionError):
        refine(**args)
    assert server.requests == []


def test_metadata_check_against_real_jpegs() -> None:
    Image = pytest.importorskip("PIL.Image")

    def encode(**options: Any) -> bytes:
        buf = io.BytesIO()
        Image.new("RGB", (32, 24), (90, 120, 30)).save(buf, "JPEG", **options)
        return buf.getvalue()

    photo_vision._check_jpeg(encode(optimize=True), 1)
    photo_vision._check_jpeg(encode(progressive=True), 1)
    exif = Image.Exif()
    exif[0x010F] = "Camera"
    for options in ({"exif": exif}, {"icc_profile": b"p" * 200}, {"comment": b"hi"}):
        with pytest.raises(VisionError, match="metadata"):
            photo_vision._check_jpeg(encode(**options), 1)
