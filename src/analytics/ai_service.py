import asyncio
import httpx
import os
from functools import lru_cache
from typing import TypeVar

from google import genai
from google.genai import errors, types
from pydantic import BaseModel

DEFAULT_MODEL = "gemini-3.8-flash"
DEFAULT_FALLBACK_MODELS = "gemini-3.5-flash-lite"
RETRYABLE_CODES = {429, 500, 503, 504}
MAX_ATTEMPTS_PER_MODEL = 2
# Short enough that a hung call falls through to the fallback model
REQUEST_TIMEOUT_MS = 30_000

T = TypeVar("T", bound=BaseModel)


class AIConfigError(RuntimeError):
    pass


class AIServiceError(RuntimeError):
    pass


def get_model_name() -> str:
    return os.getenv("GEMINI_MODEL", DEFAULT_MODEL)


def get_model_chain() -> list[str]:
    fallbacks = os.getenv("GEMINI_FALLBACK_MODELS", DEFAULT_FALLBACK_MODELS)
    chain = [get_model_name()] + [m.strip() for m in fallbacks.split(",") if m.strip()]
    return list(dict.fromkeys(chain))


@lru_cache(maxsize=1)
def get_client() -> genai.Client:
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise AIConfigError(
            "GEMINI_API_KEY is not set. Add it to analytics/.env (or export it) "
            "and restart the analytics service. Get a key at https://aistudio.google.com/apikey"
        )
    return genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=REQUEST_TIMEOUT_MS))


async def generate_structured(
    *,
    system_instruction: str,
    prompt: str,
    schema: type[T],
    temperature: float = 0.7,
) -> T:
    client = get_client()
    config = types.GenerateContentConfig(
        system_instruction=system_instruction,
        temperature=temperature,
        response_mime_type="application/json",
        response_schema=schema,
    )
    response = None
    last_error: Exception | None = None
    for model in get_model_chain():
        for attempt in range(1, MAX_ATTEMPTS_PER_MODEL + 1):
            try:
                response = await client.aio.models.generate_content(
                    model=model, contents=prompt, config=config
                )
                break
            except errors.APIError as e:
                last_error = e
                if e.code not in RETRYABLE_CODES:
                    raise AIServiceError(f"Gemini request failed ({model}): {e}") from e
                print(f"[ai_service] {model} unavailable ({e.code}), attempt {attempt}/{MAX_ATTEMPTS_PER_MODEL}")
                if attempt < MAX_ATTEMPTS_PER_MODEL:
                    await asyncio.sleep(2 ** (attempt - 1))
            except httpx.TimeoutException as e:
                # A hung model won't get faster on retry, so I move on to the next model
                last_error = e
                print(f"[ai_service] {model} timed out, trying next model")
                break
            except Exception as e:
                raise AIServiceError(f"Gemini request failed ({model}): {e}") from e
        if response is not None:
            break

    if response is None:
        raise AIServiceError(f"All Gemini models are overloaded: {last_error}") from last_error

    parsed = response.parsed
    if isinstance(parsed, schema):
        return parsed
    try:
        return schema.model_validate_json(response.text or "")
    except Exception as e:
        raise AIServiceError("Gemini returned a response that does not match the expected schema") from e
