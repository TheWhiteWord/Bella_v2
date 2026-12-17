"""Unit tests for src/inference/config.py (endpoint configuration)."""
import pytest

from src.inference import config


def test_base_url_default(monkeypatch):
    monkeypatch.delenv("BELLA_BASE_URL", raising=False)
    for service in (None, "chat", "tts", "stt"):
        for var in ("BELLA_CHAT_BASE_URL", "BELLA_TTS_BASE_URL", "BELLA_STT_BASE_URL"):
            monkeypatch.delenv(var, raising=False)
        assert config.base_url(service) == "http://localhost:8080/v1"


def test_base_url_shared_override(monkeypatch):
    monkeypatch.setenv("BELLA_BASE_URL", "http://192.168.1.10:9000/v1/")
    for var in ("BELLA_CHAT_BASE_URL", "BELLA_TTS_BASE_URL", "BELLA_STT_BASE_URL"):
        monkeypatch.delenv(var, raising=False)
    for service in (None, "chat", "tts", "stt"):
        assert config.base_url(service) == "http://192.168.1.10:9000/v1"


def test_base_url_service_override(monkeypatch):
    monkeypatch.setenv("BELLA_BASE_URL", "http://localhost:8080/v1")
    monkeypatch.setenv("BELLA_TTS_BASE_URL", "http://localhost:9000/v1")
    assert config.base_url("tts") == "http://localhost:9000/v1"
    assert config.base_url("chat") == "http://localhost:8080/v1"
    assert config.base_url("stt") == "http://localhost:8080/v1"


def test_model_and_voice_getters(monkeypatch):
    monkeypatch.setenv("BELLA_CHAT_MODEL", " qwen-27B-Q2 ")
    monkeypatch.setenv("BELLA_TTS_MODEL", "pocket_tts")
    monkeypatch.setenv("BELLA_TTS_VOICE", "alba")
    monkeypatch.setenv("BELLA_STT_MODEL", "qwen3_asr")

    assert config.chat_model() == "qwen-27B-Q2"
    assert config.tts_model() == "pocket_tts"
    assert config.tts_voice() == "alba"
    assert config.stt_model() == "qwen3_asr"


def test_model_getters_unset(monkeypatch):
    for var in ("BELLA_CHAT_MODEL", "BELLA_TTS_MODEL", "BELLA_TTS_VOICE", "BELLA_STT_MODEL"):
        monkeypatch.delenv(var, raising=False)
    assert config.chat_model() is None
    assert config.tts_model() is None
    assert config.tts_voice() is None
    assert config.stt_model() is None


def test_tts_sample_rate(monkeypatch):
    monkeypatch.delenv("BELLA_TTS_SAMPLE_RATE", raising=False)
    assert config.tts_sample_rate() == 24000

    monkeypatch.setenv("BELLA_TTS_SAMPLE_RATE", "16000")
    assert config.tts_sample_rate() == 16000

    # Invalid values fall back to the default rather than crashing
    monkeypatch.setenv("BELLA_TTS_SAMPLE_RATE", "not-a-number")
    assert config.tts_sample_rate() == 24000


def test_chat_effort(monkeypatch):
    # Default: thinking off for snappy voice replies
    monkeypatch.delenv("BELLA_CHAT_EFFORT", raising=False)
    assert config.chat_effort() == "none"

    # Explicit values pass through
    monkeypatch.setenv("BELLA_CHAT_EFFORT", "LOW")
    assert config.chat_effort() == "low"

    # Model-default thinking: field omitted
    for value in ("on", "auto", ""):
        monkeypatch.setenv("BELLA_CHAT_EFFORT", value)
        assert config.chat_effort() is None


def test_chat_reasoning_budget(monkeypatch):
    # Unset/empty: no budget (field omitted, model thinks per its default)
    for value in (None, ""):
        if value is None:
            monkeypatch.delenv("BELLA_CHAT_REASONING_BUDGET", raising=False)
        else:
            monkeypatch.setenv("BELLA_CHAT_REASONING_BUDGET", value)
        assert config.chat_reasoning_budget() is None

    # Integer budgets pass through (0 = force the end tag immediately)
    monkeypatch.setenv("BELLA_CHAT_REASONING_BUDGET", "64")
    assert config.chat_reasoning_budget() == 64
    monkeypatch.setenv("BELLA_CHAT_REASONING_BUDGET", " 384 ")
    assert config.chat_reasoning_budget() == 384

    # Invalid values are unset, never a crash in the voice loop
    monkeypatch.setenv("BELLA_CHAT_REASONING_BUDGET", "small")
    assert config.chat_reasoning_budget() is None


def test_stream_chat_default_on(monkeypatch):
    monkeypatch.delenv("BELLA_STREAM_CHAT", raising=False)
    assert config.stream_chat() is True

    monkeypatch.setenv("BELLA_STREAM_CHAT", "")
    assert config.stream_chat() is True

    monkeypatch.setenv("BELLA_STREAM_CHAT", "   ")
    assert config.stream_chat() is True


def test_stream_chat_falsy_values_off(monkeypatch):
    for value in ("0", "false", "off", "no", "FALSE", "Off", " 0 ", " off "):
        monkeypatch.setenv("BELLA_STREAM_CHAT", value)
        assert config.stream_chat() is False, value


def test_stream_chat_truthy_values_on(monkeypatch):
    for value in ("1", "true", "on", "yes", "stream", "whatever"):
        monkeypatch.setenv("BELLA_STREAM_CHAT", value)
        assert config.stream_chat() is True, value


def test_eou_default_on(monkeypatch):
    monkeypatch.delenv("BELLA_EOU", raising=False)
    assert config.eou() is True

    monkeypatch.setenv("BELLA_EOU", "")
    assert config.eou() is True

    monkeypatch.setenv("BELLA_EOU", "   ")
    assert config.eou() is True


def test_eou_falsy_values_off(monkeypatch):
    for value in ("0", "false", "off", "no", "FALSE", "Off", " 0 ", " off "):
        monkeypatch.setenv("BELLA_EOU", value)
        assert config.eou() is False, value


def test_eou_truthy_values_on(monkeypatch):
    for value in ("1", "true", "on", "yes", "eou", "whatever"):
        monkeypatch.setenv("BELLA_EOU", value)
        assert config.eou() is True, value


def test_barge_in_default_on(monkeypatch):
    monkeypatch.delenv("BELLA_BARGE_IN", raising=False)
    assert config.barge_in() is True

    monkeypatch.setenv("BELLA_BARGE_IN", "")
    assert config.barge_in() is True

    monkeypatch.setenv("BELLA_BARGE_IN", "   ")
    assert config.barge_in() is True


def test_barge_in_falsy_values_off(monkeypatch):
    for value in ("0", "false", "off", "no", "FALSE", "Off", " 0 ", " off "):
        monkeypatch.setenv("BELLA_BARGE_IN", value)
        assert config.barge_in() is False, value


def test_barge_in_truthy_values_on(monkeypatch):
    for value in ("1", "true", "on", "yes", "barge", "whatever"):
        monkeypatch.setenv("BELLA_BARGE_IN", value)
        assert config.barge_in() is True, value
