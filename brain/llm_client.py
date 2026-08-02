from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel

from config.settings import LLMProvider, settings

Message = tuple[str, str]  # (role, content) - role is "user" or "assistant"


@dataclass
class LLMResult:
    text: str
    parsed: Any | None = None  # populated iff response_schema was given and parsing succeeded


class LLMClient(ABC):
    """Provider-agnostic interface the Brain/Planner talk to.

    Swapping providers means adding a new implementation here - brain.py and
    planner.py never import a provider SDK directly.
    """

    @abstractmethod
    def generate(
        self,
        *,
        messages: list[Message],
        system_instruction: str | None = None,
        json_mode: bool = False,
        response_schema: type[BaseModel] | None = None,
    ) -> LLMResult: ...


class GeminiLLMClient(LLMClient):
    def __init__(self) -> None:
        if not settings.gemini_api_key:
            raise RuntimeError("GEMINI_API_KEY is not set - add it to .env.")
        from google import genai

        self._client = genai.Client(api_key=settings.gemini_api_key)

    def generate(
        self,
        *,
        messages: list[Message],
        system_instruction: str | None = None,
        json_mode: bool = False,
        response_schema: type[BaseModel] | None = None,
    ) -> LLMResult:
        from google.genai import types

        contents = [
            types.Content(role="model" if role == "assistant" else "user", parts=[types.Part(text=content)])
            for role, content in messages
        ]

        config_kwargs: dict[str, Any] = {}
        if system_instruction:
            config_kwargs["system_instruction"] = system_instruction
        if response_schema is not None:
            config_kwargs["response_mime_type"] = "application/json"
            config_kwargs["response_schema"] = response_schema
        elif json_mode:
            config_kwargs["response_mime_type"] = "application/json"

        response = self._client.models.generate_content(
            model=settings.llm_model,
            contents=contents,
            config=types.GenerateContentConfig(**config_kwargs),
        )
        parsed = getattr(response, "parsed", None) if response_schema is not None else None
        return LLMResult(text=response.text, parsed=parsed)


class OpenAILLMClient(LLMClient):
    """Also the base for any OpenAI-API-compatible provider (e.g. OpenRouter) -
    subclasses just pass a different key/base_url into `__init__`."""

    def __init__(self, api_key: str | None = None, base_url: str | None = None) -> None:
        key = api_key if api_key is not None else settings.openai_api_key
        if not key:
            raise RuntimeError("OPENAI_API_KEY is not set - add it to .env.")
        from openai import OpenAI

        self._client = OpenAI(api_key=key, base_url=base_url)

    def generate(
        self,
        *,
        messages: list[Message],
        system_instruction: str | None = None,
        json_mode: bool = False,
        response_schema: type[BaseModel] | None = None,
    ) -> LLMResult:
        chat_messages: list[dict[str, str]] = []
        if system_instruction:
            chat_messages.append({"role": "system", "content": system_instruction})
        chat_messages += [{"role": role, "content": content} for role, content in messages]

        if response_schema is not None:
            completion = self._client.beta.chat.completions.parse(
                model=settings.llm_model,
                messages=chat_messages,
                response_format=response_schema,
            )
            choice = completion.choices[0].message
            return LLMResult(text=choice.content or "", parsed=choice.parsed)

        extra: dict[str, Any] = {}
        if json_mode:
            extra["response_format"] = {"type": "json_object"}

        completion = self._client.chat.completions.create(
            model=settings.llm_model,
            messages=chat_messages,
            **extra,
        )
        return LLMResult(text=completion.choices[0].message.content or "", parsed=None)


class OpenRouterLLMClient(OpenAILLMClient):
    """OpenRouter proxies many providers behind one OpenAI-compatible API.

    `llm_model` must be an OpenRouter-style id (e.g. `openai/gpt-4o-mini`),
    not a bare model name.
    """

    def __init__(self) -> None:
        if not settings.openrouter_api_key:
            raise RuntimeError("OPENROUTER_API_KEY is not set - add it to .env.")
        super().__init__(api_key=settings.openrouter_api_key, base_url=settings.openrouter_base_url)


def get_client() -> LLMClient:
    """Construct the configured provider's client from settings (never hardcode keys)."""
    if settings.llm_provider == LLMProvider.GEMINI:
        return GeminiLLMClient()
    if settings.llm_provider == LLMProvider.OPENAI:
        return OpenAILLMClient()
    if settings.llm_provider == LLMProvider.OPENROUTER:
        return OpenRouterLLMClient()
    raise RuntimeError(
        f"LLM provider '{settings.llm_provider.value}' isn't wired up yet - "
        "only gemini, openai, and openrouter are implemented."
    )


def generate_text(prompt: str) -> str:
    return get_client().generate(messages=[("user", prompt)]).text
