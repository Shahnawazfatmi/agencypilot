"""AI is optional and must fail safe: any provider problem -> None -> template text.

No test here talks to a real provider: clients are replaced with fakes.
"""
from types import SimpleNamespace

import httpx
import openai
import pytest

import app.llm as llm
from app.core.config import get_settings
from app.llm import anthropic_provider, openai_provider


@pytest.fixture
def enabled(monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_enabled", True)
    monkeypatch.setattr(get_settings(), "llm_provider", "openai")


class FakeResponses:
    def __init__(self, result=None, error=None):
        self.result, self.error, self.calls = result, error, []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return self.result


def _fake_client(monkeypatch, responses):
    monkeypatch.setattr(openai_provider, "_get_client", lambda: SimpleNamespace(responses=responses))


def test_openai_success_and_request_shape(monkeypatch, enabled):
    fake = FakeResponses(SimpleNamespace(status="completed", output_text=" Summary ", incomplete_details=None,
                                         usage=SimpleNamespace(input_tokens=10, output_tokens=5)))
    _fake_client(monkeypatch, fake)
    assert llm.write_text("sys", "facts") == "Summary"
    call = fake.calls[0]
    assert call["store"] is False and call["instructions"] == "sys" and call["input"] == "facts"
    assert call["model"] == get_settings().openai_model


def test_openai_incomplete_response_falls_back(monkeypatch, enabled):
    fake = FakeResponses(SimpleNamespace(status="incomplete", output_text="partial",
                                         incomplete_details=SimpleNamespace(reason="max_output_tokens"), usage=None))
    _fake_client(monkeypatch, fake)
    assert llm.write_text("sys", "facts") is None


def test_openai_errors_fall_back(monkeypatch, enabled):
    req = httpx.Request("POST", "https://api.openai.com/v1/responses")
    for err in (openai.AuthenticationError("bad key", response=httpx.Response(401, request=req), body=None),
                openai.RateLimitError("quota", response=httpx.Response(429, request=req), body=None),
                openai.APIConnectionError(request=req)):
        _fake_client(monkeypatch, FakeResponses(error=err))
        assert llm.write_text("sys", "facts") is None


def test_openai_missing_key_falls_back(monkeypatch, enabled):
    monkeypatch.setattr(get_settings(), "openai_api_key", "")
    monkeypatch.setattr(openai_provider, "_client", None)
    assert llm.write_text("sys", "facts") is None


def test_anthropic_no_credentials_falls_back(monkeypatch, enabled):
    monkeypatch.setattr(get_settings(), "llm_provider", "anthropic")

    def no_creds():
        raise TypeError('"Could not resolve authentication method. Expected one of api_key..."')

    monkeypatch.setattr(anthropic_provider, "_get_client", no_creds)
    assert llm.write_text("sys", "facts") is None


def test_disabled_returns_none(monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_enabled", False)
    assert llm.write_text("sys", "facts") is None
