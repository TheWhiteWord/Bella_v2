"""Mock inference endpoint for Bella's tests.

Implements the subset of the OpenAI-compatible wire format the app relies on:

  GET  /v1/models                  -> model list
  GET  /v1/audio/voices?model=<id> -> voice list
  POST /v1/audio/speech            -> SSE speech.audio.delta stream (base64
                                       PCM) when "stream_format": "sse" is
                                       requested, whole WAV otherwise
  POST /v1/audio/transcriptions    -> {"text": ...} (multipart)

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
