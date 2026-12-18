import json

from trace_status import TraceTail, parse_trace_line


def write(path, *events, mode="a"):
    with open(path, mode) as f:
        for e in events:
            f.write((e if isinstance(e, str) else json.dumps(e)) + "\n")


def test_parse_line_variants():
    assert parse_trace_line('{"kind": "state", "state": "SPEAKING"}')["state"] == "SPEAKING"
    assert parse_trace_line(b'{"kind": "x"}') == {"kind": "x"}
    assert parse_trace_line("") is None
    assert parse_trace_line("not json") is None
    assert parse_trace_line("[1, 2]") is None


def test_missing_file_is_quiet(tmp_path):
    tail = TraceTail(str(tmp_path / "nope.jsonl"))
    assert tail.poll() == []
    assert tail.state is None


def test_tracks_latest_state_incrementally(tmp_path):
    p = tmp_path / "t.jsonl"
    tail = TraceTail(str(p))
    write(p, {"kind": "state", "state": "WARMUP"}, {"kind": "warmup.tts", "ms": 5})
    assert len(tail.poll()) == 2 and tail.state == "WARMUP"
    assert tail.poll() == []
    write(p, {"kind": "state", "state": "LISTENING"}, {"kind": "state", "state": "THINKING"})
    tail.poll()
    assert tail.state == "THINKING"


def test_non_state_events_do_not_change_state(tmp_path):
    p = tmp_path / "t.jsonl"
    tail = TraceTail(str(p))
    write(p, {"kind": "state", "state": "SPEAKING"}, {"kind": "chat.chunk", "text": "hi"})
    tail.poll()
    assert tail.state == "SPEAKING"


def test_half_written_line_waits_for_completion(tmp_path):
    p = tmp_path / "t.jsonl"
    tail = TraceTail(str(p))
    with open(p, "w") as f:
        f.write('{"kind": "state", "state": "THIN')
    assert tail.poll() == [] and tail.state is None
    with open(p, "a") as f:
        f.write('KING"}\n')
    tail.poll()
    assert tail.state == "THINKING"


def test_malformed_lines_are_skipped(tmp_path):
    p = tmp_path / "t.jsonl"
    tail = TraceTail(str(p))
    write(p, "garbage", {"kind": "state", "state": "LISTENING"}, "{broken")
    assert len(tail.poll()) == 1
    assert tail.state == "LISTENING"


def test_truncation_resets_state(tmp_path):
    """tracer.reset() truncates the file when a new engine run starts."""
    p = tmp_path / "t.jsonl"
    tail = TraceTail(str(p))
    write(p, {"kind": "state", "state": "SPEAKING"}, {"kind": "chat.chunk", "text": "a" * 50})
    tail.poll()
    assert tail.state == "SPEAKING"
    write(p, mode="w")  # truncated, nothing written yet
    tail.poll()
    assert tail.state is None
    write(p, {"kind": "state", "state": "WARMUP"})
    tail.poll()
    assert tail.state == "WARMUP"


def test_tracks_user_speech(tmp_path):
    p = tmp_path / "t.jsonl"
    tail = TraceTail(str(p))
    assert tail.user_speaking is False
    write(p, {"kind": "user_speech", "active": True})
    tail.poll()
    assert tail.user_speaking is True
    write(p, {"kind": "user_speech", "active": False})
    tail.poll()
    assert tail.user_speaking is False


def test_truncation_resets_user_speech(tmp_path):
    p = tmp_path / "t.jsonl"
    tail = TraceTail(str(p))
    write(p, {"kind": "user_speech", "active": True}, {"kind": "state", "state": "LISTENING"})
    tail.poll()
    assert tail.user_speaking is True
    write(p, mode="w")
    tail.poll()
    assert tail.user_speaking is False and tail.state is None


def test_default_path_honours_env(monkeypatch, tmp_path):
    monkeypatch.setenv("BELLA_TRACE_FILE", str(tmp_path / "x.jsonl"))
    assert TraceTail().path == str(tmp_path / "x.jsonl")
