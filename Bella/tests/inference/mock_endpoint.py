"""Mock inference endpoint for Bella's tests.

Implements the subset of the OpenAI-compatible wire format the app relies on:

  GET  /v1/models                  -> model list
  GET  /v1/audio/voices?model=<id> -> voice list
  POST /v1/audio/speech            -> SSE speech.audio.delta stream (base64
                                       PCM) when "stream_format": "sse" is
                                       requested, whole WAV otherwise
  POST /v1/audio/transcriptions    -> {"text": ...} (multipart)
  POST /v1/chat/completions        -> chat completion / SSE chunks
  POST /v1/tasks/run               -> qwen_audio_jev decision (task cls,
                                       decision_type noul)

Usage:
    as a library:  server = MockEndpoint(); server.start(); ... server.stop()
    standalone:    python mock_endpoint.py [port]
"""
import base64
import io
import json
import math
import struct
import sys
import threading
import time
import wave
from http.server import BaseHTTPRequestHandler, HTTPServer

MODELS = {"data": [
    {"id": "mock-chat", "object": "model"},
    {"id": "pocket_tts", "object": "model"},
    {"id": "qwen3_asr", "object": "model"},
]}

VOICES = {"model": "pocket_tts", "voices": ["alba", "anna", "bella"]}

# Chat response body served by POST /v1/chat/completions (both wire
# formats); tests override this per case via monkeypatch.
CHAT_RESPONSE_TEXT = "This is a mock chat response with several words."

# Chat request bodies seen by POST /v1/chat/completions, newest last;
# tests read (and clear) this to assert prompt construction.
CHAT_REQUESTS = []

# Decision served by POST /v1/tasks/run (task cls, decision_type noul);
# tests override this per case via monkeypatch. The wire shape mirrors
# audiocpp_server: custom_schema_output.data.answers[question_id].noul.
JEV_TASK_RESPONSE_P = 0.95
JEV_TASK_WALL_MS = 42.0
# Handler delay for the tasks route, seconds; tests raise it to force
# client-side timeouts. The server is threaded, so only this request
# stalls.
JEV_TASK_DELAY_S = 0.0

# Request bodies seen by POST /v1/tasks/run, newest last; tests read
# (and clear) this to assert what the client sent.
JEV_TASK_REQUESTS = []

# Request bodies seen by POST /v1/systemone, newest last.
SYSTEMONE_REQUESTS = []
# The p_true returned per question when SYSTEMONE_ANSWERS is None.
SYSTEMONE_RESPONSE_P = 0.75
# Per-qid answer override ({qid: answer object}); a qid missing from
# the map gets NO answer (tests the client's missing-answer reject).
SYSTEMONE_ANSWERS = None
# When set, the route returns this raw JSON verbatim (malformed-body
# tests) and ignores everything else.
SYSTEMONE_RAW = None
# When set, the route answers 400 with this message.
SYSTEMONE_ERROR = None

# Options the qwen_audio_jev model spec declares; anything else is a 400
# on the real server, naming the option and the model spec file.
JEV_TASK_OPTIONS = (
    "question",
    "decision_type",
    "criteria",
    "pad_final_chunk",
    "question_id",
    "audio_roles",
    "score_values",
)


def jev_task_error(body) -> str | None:
    """Validation error message for a /v1/tasks/run body, or None.

    Mimics the real server's rejects: the top-level model key is
    required, the request must carry a question, inline and path audio
    are mutually exclusive, and unknown options name themselves.
    """
    if not body.get("model"):
        return "request body must include the model to run (top-level \"model\")"
    request = body.get("request")
    if not isinstance(request, dict):
        return "request body must include a \"request\" object"
    options = request.get("options") or {}
    if not isinstance(options, dict):
        return "request.options must be an object"
    text = request.get("text")
    question = options.get("question")
    if text is None and question is None:
        return "request must include \"text\" (the question to answer)"
    if text is not None and question is not None and text != question:
        return "request.text and options.question differ; provide only one"
    if isinstance(text, str) and not text.strip():
        return "request.text must not be empty"
    for key in options:
        if key not in JEV_TASK_OPTIONS:
            return (
                f"unknown option '{key}' for model family qwen_audio_jev "
                f"(declared options are in model_specs/qwen_audio_jev.json)"
            )
    if "audio" in request and "audio_base64" in request:
        return "provide only one of audio or audio_base64"
    return None

SAMPLE_RATE = 24000
TONE_SECONDS = 0.2


def tone_pcm(seconds: float = TONE_SECONDS) -> bytes:
    """A 440 Hz tone as raw int16 mono PCM at SAMPLE_RATE."""
    n = int(SAMPLE_RATE * seconds)
    return b"".join(
        struct.pack("<h", int(10000 * math.sin(2 * math.pi * 440 * i / SAMPLE_RATE)))
        for i in range(n)
    )


def tone_wav(seconds: float = TONE_SECONDS) -> bytes:
    """The same tone wrapped in a RIFF/WAVE container."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(tone_pcm(seconds))
    return buf.getvalue()


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def _json(self, payload, status=200):
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/v1/models":
            self._json(MODELS)
        elif path == "/v1/audio/voices":
            self._json(VOICES)
        else:
            self._json({"error": {"message": f"unknown path {path}"}}, status=404)

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length)

        if self.path == "/v1/audio/speech":
            body = json.loads(raw)
            if body.get("stream_format") == "sse":
                # Same wire format as audio.cpp through llama-swap:
                # JSON speech.audio.delta events, then speech.audio.done.
                pcm = tone_pcm()
                mid = len(pcm) // 2
                events = []
                for piece in (pcm[:mid], pcm[mid:]):
                    events.append("data: " + json.dumps({
                        "type": "speech.audio.delta",
                        "audio": base64.b64encode(piece).decode(),
                    }))
                    events.append("")
                events.append("data: " + json.dumps({
                    "type": "speech.audio.done",
                    "timing": {"ttft_ms": 42.0},
                }))
                events.append("data: [DONE]")
                events.append("")
                payload = "\n".join(events).encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
            else:
                wav = tone_wav()
                self.send_response(200)
                self.send_header("Content-Type", "audio/wav")
                self.send_header("Content-Length", str(len(wav)))
                self.end_headers()
                self.wfile.write(wav)

        elif self.path == "/v1/audio/transcriptions":
            has_file = b"audio/wav" in raw and b"filename=" in raw
            text = "mock transcription of the recording" if has_file else ""
            self._json({"text": text})

        elif self.path == "/v1/chat/completions":
            body = json.loads(raw)
            CHAT_REQUESTS.append(body)
            if body.get("stream"):
                # Same wire format as the OpenAI streaming API:
                # chat.completion.chunk events a few characters each,
                # a final stop chunk, then [DONE].
                pieces = [
                    CHAT_RESPONSE_TEXT[i : i + 4]
                    for i in range(0, len(CHAT_RESPONSE_TEXT), 4)
                ]
                events = []
                for piece in pieces:
                    events.append("data: " + json.dumps({
                        "id": "chatcmpl-mock",
                        "object": "chat.completion.chunk",
                        "choices": [{
                            "index": 0,
                            "delta": {"content": piece},
                            "finish_reason": None,
                        }],
                    }))
                    events.append("")
                events.append("data: " + json.dumps({
                    "id": "chatcmpl-mock",
                    "object": "chat.completion.chunk",
                    "choices": [{
                        "index": 0,
                        "delta": {},
                        "finish_reason": "stop",
                    }],
                }))
                events.append("")
                events.append("data: [DONE]")
                events.append("")
                payload = "\n".join(events).encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                # Tests stop the server right after; do not keep the
                # connection open behind the client's back.
                self.send_header("Connection", "close")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
            else:
                response = json.dumps({
                    "id": "chatcmpl-mock",
                    "object": "chat.completion",
                    "choices": [{
                        "index": 0,
                        "message": {
                            "role": "assistant",
                            "content": CHAT_RESPONSE_TEXT,
                        },
                        "finish_reason": "stop",
                    }],
                }).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                # Tests stop the server right after; do not keep the
                # connection open behind the client's back.
                self.send_header("Connection", "close")
                self.send_header("Content-Length", str(len(response)))
                self.end_headers()
                self.wfile.write(response)
        elif self.path == "/v1/tasks/run":
            if JEV_TASK_DELAY_S:
                time.sleep(JEV_TASK_DELAY_S)
            body = json.loads(raw)
            JEV_TASK_REQUESTS.append(body)
            error = jev_task_error(body)
            if error:
                self._json({"error": {"message": error}}, status=400)
                return
            options = body["request"].get("options") or {}
            question_id = options.get("question_id", "q1")
            self._json({
                "custom_schema_output": {
                    "schema": "qwen_audio_jev.decision.v1",
                    "data": {
                        "model": "qwen-audio-3.1-jev-tiny",
                        "answers": {
                            question_id: {
                                "type": "noul",
                                "noul": JEV_TASK_RESPONSE_P,
                            },
                        },
                    },
                },
                "timing": {"wall_ms": JEV_TASK_WALL_MS},
            })

        elif self.path == "/v1/systemone":
            body = json.loads(raw)
            SYSTEMONE_REQUESTS.append(body)
            if SYSTEMONE_RAW is not None:
                self._json(SYSTEMONE_RAW)
                return
            if SYSTEMONE_ERROR:
                self._json({"error": {"message": SYSTEMONE_ERROR}},
                           status=400)
                return
            if not isinstance(body.get("state"), str) or not body.get("questions"):
                self._json({"error": {"message": "state and questions are required"}},
                           status=400)
                return
            answers = {}
            for qid in body["questions"]:
                if SYSTEMONE_ANSWERS is not None:
                    # per-qid override; a qid absent from the map gets
                    # no answer at all (the client must reject that)
                    if qid in SYSTEMONE_ANSWERS:
                        answers[qid] = SYSTEMONE_ANSWERS[qid]
                else:
                    answers[qid] = {"type": "noul",
                                    "noul": SYSTEMONE_RESPONSE_P}
            self._json({"model": "kev-4b", "answers": answers,
                        "usage": {"input_tokens": 10, "output_tokens": 0}})

        else:
            self._json({"error": {"message": f"unknown path {self.path}"}}, status=404)


class MockEndpoint:
    """Threaded mock endpoint. start() picks a free port (or a given one) and
    serves until stop(); base_url is the OpenAI-style base URL to configure
    clients with."""

    def __init__(self, host: str = "127.0.0.1", port: int = 0):
        self._host = host
        self._port = port
        self._server = None
        self._thread = None

    @property
    def port(self) -> int:
        return self._server.server_address[1]

    @property
    def base_url(self) -> str:
        return f"http://{self._host}:{self.port}/v1"

    def start(self):
        self._server = HTTPServer((self._host, self._port), _Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self

    def stop(self):
        if self._server:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
            self._thread.join(timeout=5.0)
            self._thread = None


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 18080
    server = MockEndpoint(port=port).start()
    print(f"mock endpoint on {server.base_url}", flush=True)
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        server.stop()
