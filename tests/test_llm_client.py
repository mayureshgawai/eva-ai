from __future__ import annotations

import pytest

from brain import llm_client
from brain.llm_client import GeminiLLMClient, OpenAILLMClient, OpenRouterLLMClient, get_client
from config.settings import LLMProvider


def test_get_client_returns_gemini_client_when_configured(monkeypatch) -> None:
    monkeypatch.setattr(llm_client.settings, "llm_provider", LLMProvider.GEMINI)
    monkeypatch.setattr(llm_client.settings, "gemini_api_key", "fake-key")

    client = get_client()

    assert isinstance(client, GeminiLLMClient)


def test_get_client_raises_when_gemini_key_missing(monkeypatch) -> None:
    monkeypatch.setattr(llm_client.settings, "llm_provider", LLMProvider.GEMINI)
    monkeypatch.setattr(llm_client.settings, "gemini_api_key", None)

    with pytest.raises(RuntimeError, match="GEMINI_API_KEY"):
        get_client()


def test_get_client_returns_openai_client_when_configured(monkeypatch) -> None:
    monkeypatch.setattr(llm_client.settings, "llm_provider", LLMProvider.OPENAI)
    monkeypatch.setattr(llm_client.settings, "openai_api_key", "fake-key")

    client = get_client()

    assert isinstance(client, OpenAILLMClient)


def test_get_client_raises_when_openai_key_missing(monkeypatch) -> None:
    monkeypatch.setattr(llm_client.settings, "llm_provider", LLMProvider.OPENAI)
    monkeypatch.setattr(llm_client.settings, "openai_api_key", None)

    with pytest.raises(RuntimeError, match="OPENAI_API_KEY"):
        get_client()


def test_get_client_returns_openrouter_client_when_configured(monkeypatch) -> None:
    monkeypatch.setattr(llm_client.settings, "llm_provider", LLMProvider.OPENROUTER)
    monkeypatch.setattr(llm_client.settings, "openrouter_api_key", "fake-key")

    client = get_client()

    assert isinstance(client, OpenRouterLLMClient)
    # OpenRouter is implemented as an OpenAI-compatible client with a different base_url
    assert isinstance(client, OpenAILLMClient)


def test_get_client_raises_when_openrouter_key_missing(monkeypatch) -> None:
    monkeypatch.setattr(llm_client.settings, "llm_provider", LLMProvider.OPENROUTER)
    monkeypatch.setattr(llm_client.settings, "openrouter_api_key", None)

    with pytest.raises(RuntimeError, match="OPENROUTER_API_KEY"):
        get_client()


def test_get_client_raises_for_unsupported_provider(monkeypatch) -> None:
    monkeypatch.setattr(llm_client.settings, "llm_provider", LLMProvider.ANTHROPIC)

    with pytest.raises(RuntimeError, match="isn't wired up yet"):
        get_client()
