"""Google Gemini AI Provider implementation (Zero-Cost Free Tier Target).
Uses the official google-genai SDK for multimodal audio transcription and structured JSON generation.
"""
import asyncio
import logging
from typing import Any, Type, TypeVar
from pydantic import BaseModel

from app.ai.provider_interface import AIProvider, TranscriptionResult, UsageMetadata
from app.config.settings import settings

logger = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)

class GeminiProvider(AIProvider):
    def __init__(self, api_key: str | None = None, model: str | None = None):
        self.api_key = api_key or settings.GEMINI_API_KEY
        self.model_name = model or settings.GEMINI_MODEL
        self.transcription_model_name = settings.GEMINI_TRANSCRIPTION_MODEL
        self._client = None

    @property
    def provider_name(self) -> str:
        return "gemini"

    def _get_client(self):
        if self._client is None:
            if not self.api_key:
                raise ValueError("GEMINI_API_KEY is not configured in settings or environment.")
            import os
            os.environ["GOOGLE_GENAI_API_VERSION"] = "v1beta"
            from google import genai
            from google.genai import types
            self._client = genai.Client(
                api_key=self.api_key,
                http_options=types.HttpOptions(api_version="v1beta", timeout=60000),
            )
        return self._client

    async def transcribe_audio(
        self,
        audio_bytes: bytes,
        mime_type: str = "audio/ogg"
    ) -> tuple[TranscriptionResult, UsageMetadata]:
        """Transcribes audio using Gemini's native multimodal input capability.
        Runs in an async thread to prevent blocking the FastAPI event loop.
        """
        client = self._get_client()
        from google.genai import types

        prompt = (
            "Transcribe this voice recording with high technical accuracy. "
            "Preserve exact spoken words, developer terms, framework names, and sentence structure. "
            "Do not summarize, do not clean up grammar quirks, and do not add filler."
        )

        part = types.Part.from_bytes(data=audio_bytes, mime_type=mime_type)

        candidate_models = [self.transcription_model_name, "gemini-3.1-flash-lite", "gemini-3.5-flash-lite", "gemini-3.5-flash", "gemini-3.8-flash"]
        seen = set()
        candidate_models = [m for m in candidate_models if m and not (m in seen or seen.add(m))]

        last_err = None
        for model in candidate_models:
            try:
                def _call_api():
                    return client.models.generate_content(
                        model=model,
                        contents=[part, prompt]
                    )

                response = await asyncio.to_thread(_call_api)
                in_tokens = response.usage_metadata.prompt_token_count if response.usage_metadata else 0
                out_tokens = response.usage_metadata.candidates_token_count if response.usage_metadata else 0

                usage = UsageMetadata(
                    provider="gemini",
                    model=model,
                    operation="transcription",
                    input_tokens=in_tokens or 0,
                    output_tokens=out_tokens or 0,
                    estimated_cost=0.0  # Free tier
                )

                result = TranscriptionResult(
                    text=response.text.strip(),
                    language="en"
                )
                return result, usage
            except Exception as e:
                last_err = e
                logger.warning(f"Gemini audio transcription model '{model}' failed: {e}. Trying next candidate...")

        raise last_err

    async def _call_with_retry_and_fallback(
        self,
        contents: Any,
        config: Any,
        primary_model: str
    ) -> tuple[Any, str]:
        """Calls Gemini API with automatic exponential backoff on 503/429 and fallback models."""
        client = self._get_client()
        candidate_models = [primary_model]
        # Robust production fallback models; put fast flash-lite models ahead of heavy models on 503/timeout
        fallbacks = ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3.5-flash", "gemini-3.8-flash"]
        for f in fallbacks:
            if f not in candidate_models:
                candidate_models.append(f)

        last_err = None
        for model in candidate_models:
            active_config = config
            for attempt in range(1, 3):
                try:
                    logger.info(f"Gemini invoking model '{model}' (attempt {attempt}/2)...")
                    def _call():
                        return client.models.generate_content(
                            model=model,
                            contents=contents,
                            config=active_config
                        )
                    response = await asyncio.to_thread(_call)
                    return response, model
                except Exception as e:
                    last_err = e
                    err_str = str(e).lower()
                    if "thinking" in err_str and hasattr(active_config, "thinking_config") and active_config.thinking_config is not None:
                        logger.warning(f"Model '{model}' rejected thinking_config; retrying without thinking_config...")
                        active_config = active_config.model_copy(update={"thinking_config": None})
                        continue
                    is_overloaded_or_timeout = any(
                        code in err_str
                        for code in ["503", "504", "unavailable", "high demand", "deadline_exceeded", "timed out", "timeout"]
                    )
                    if is_overloaded_or_timeout:
                        logger.warning(f"Gemini model '{model}' unavailable/timed out ({e}); failing over immediately...")
                        break
                    is_rate_limit = any(
                        code in err_str
                        for code in ["429", "resource_exhausted", "quota"]
                    )
                    if is_rate_limit and attempt < 2:
                        backoff = 1.5 * attempt
                        logger.warning(
                            f"Gemini model '{model}' rate-limited on attempt {attempt}: {e}. "
                            f"Retrying in {backoff}s..."
                        )
                        await asyncio.sleep(backoff)
                    else:
                        logger.error(f"Gemini model '{model}' failed: {e}")
                        break

            logger.warning(f"Gemini model '{model}' failed. Switching to fallback candidate...")

        raise last_err

    async def generate_text(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.7,
        max_tokens: int = 16384
    ) -> tuple[str, UsageMetadata]:
        """Generates regular text/markdown using Gemini with auto-retry and fallbacks."""
        from google.genai import types

        effective_max = max(max_tokens, 2048)
        req_timeout_ms = 15000 if max_tokens <= 2048 else 60000
        config = types.GenerateContentConfig(
            system_instruction=system_prompt,
            temperature=temperature,
            max_output_tokens=effective_max,
            thinking_config=types.ThinkingConfig(thinking_budget=256 if max_tokens <= 2048 else 512),
            http_options=types.HttpOptions(api_version="v1beta", timeout=req_timeout_ms),
        )

        response, used_model = await self._call_with_retry_and_fallback(
            contents=user_prompt,
            config=config,
            primary_model=self.model_name
        )

        in_tokens = response.usage_metadata.prompt_token_count if response.usage_metadata else 0
        out_tokens = response.usage_metadata.candidates_token_count if response.usage_metadata else 0

        usage = UsageMetadata(
            provider="gemini",
            model=used_model,
            operation="generate_text",
            input_tokens=in_tokens or 0,
            output_tokens=out_tokens or 0,
            estimated_cost=0.0
        )
        return response.text.strip(), usage

    @staticmethod
    def _clean_json_text(raw: str) -> str:
        text = (raw or "").strip()
        if text.startswith("```"):
            lines = text.splitlines()
            if lines and lines[0].startswith("```"):
                lines = lines[1:]
            if lines and lines[-1].strip() == "```":
                lines = lines[:-1]
            text = "\n".join(lines).strip()
        return text

    async def generate_structured(
        self,
        system_prompt: str,
        user_prompt: str,
        response_schema: Type[T],
        temperature: float = 0.2,
        max_tokens: int = 16384
    ) -> tuple[T, UsageMetadata]:
        """Generates structured output strictly validated against response_schema with auto-retry."""
        from google.genai import types

        # Thinking models consume thoughtsTokenCount from max_output_tokens; cap thinking and ensure safe floor
        effective_max = max(max_tokens, 4096)
        budget = 0 if max_tokens <= 1024 else 256

        last_parse_err = None
        for parse_attempt in range(2):
            cur_max = effective_max if parse_attempt == 0 else max(effective_max * 2, 8192)
            cur_budget = budget if parse_attempt == 0 else 0

            req_timeout_ms = 15000 if max_tokens <= 2048 else 60000
            config = types.GenerateContentConfig(
                system_instruction=system_prompt,
                temperature=temperature,
                max_output_tokens=cur_max,
                response_mime_type="application/json",
                response_schema=response_schema,
                thinking_config=types.ThinkingConfig(thinking_budget=cur_budget),
                http_options=types.HttpOptions(api_version="v1beta", timeout=req_timeout_ms),
            )

            response, used_model = await self._call_with_retry_and_fallback(
                contents=user_prompt,
                config=config,
                primary_model=self.model_name
            )

            in_tokens = response.usage_metadata.prompt_token_count if response.usage_metadata else 0
            out_tokens = response.usage_metadata.candidates_token_count if response.usage_metadata else 0

            try:
                clean_json = self._clean_json_text(response.text)
                parsed = response_schema.model_validate_json(clean_json)
                usage = UsageMetadata(
                    provider="gemini",
                    model=used_model,
                    operation="generate_structured",
                    input_tokens=in_tokens or 0,
                    output_tokens=out_tokens or 0,
                    estimated_cost=0.0
                )
                return parsed, usage
            except Exception as e:
                last_parse_err = e
                logger.warning(
                    f"Structured JSON validation failed on attempt {parse_attempt + 1}/2 "
                    f"(model={used_model}, len={len(response.text or '')}): {e}"
                )

        raise last_parse_err
