"""Mock inference endpoint for smoke-testing Bella's remote clients.

Implements the subset of the wire format the app relies on:
  GET  /v1/models                       -> OpenAI model list
  GET  /v1/audio/voices?model=<id>      -> voice list
  POST /v1/audio/speech                 -> SSE speech.audio.delta stream (base64 PCM)
                                           or whole WAV when stream_format is absent
  POST /v1/audio/transcriptions         -> {"text": "..."} (multipart)

Run: python mock_endpoint.py [port]
"""
import base64
import io
import json
import sys
import wave
from http.server import BaseHTTPRequestHandler, HTTPServer

MODELS = {"data": [
    {"id": "mock-chat", "object": "model"},
    {"id": "pocket_tts", "object": "model"},
    {"id": "qwen3_asr", "object": "model"},
]}

VOICES = {"model": "pocket_tts", "voices": ["alba", "anna", "bella"]}

SAMPLE_RATE = 24000


def tone_wav(seconds=0.2):
    import math
    import struct
    n = int(SAMPLE_RATE * seconds)
    frames = b"".join(
        struct.pack("<h", int(10000 * math.sin(2 * math.pi * 440 * i / SAMPLE_RATE)))
        for i in range(n)
    )
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(frames)
    return buf.getvalue(), frames


class Handler(BaseHTTPRequestHandler):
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
            wav, pcm = tone_wav()
            if body.get("stream_format") == "sse":
                # Two deltas then done, like speech.audio.delta events
                mid = len(pcm) // 2
                events = []
                for piece in (pcm[:mid], pcm[mid:]):
                    events.append("event: speech.audio.delta")
                    events.append("data: " + base64.b64encode(piece).decode())
                    events.append("")
                events.append("data: [DONE]")
                events.append("")
                payload = ("\n".join(events)).encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
            else:
                self.send_response(200)
                self.send_header("Content-Type", "audio/wav")
                self.send_header("Content-Length", str(len(wav)))
                self.end_headers()
                self.wfile.write(wav)

        elif self.path == "/v1/audio/transcriptions":
            # multipart: just confirm the file bytes arrived
            has_file = b"audio/wav" in raw and b"filename=" in raw
            text = "mock transcription of the recording" if has_file else ""
            self._json({"text": text})
        else:
            self._json({"error": {"message": f"unknown path {self.path}"}}, status=404)


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 18080
    server = HTTPServer(("127.0.0.1", port), Handler)
    print(f"mock endpoint on http://127.0.0.1:{port}/v1", flush=True)
    server.serve_forever()
