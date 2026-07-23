"""
Configurable LLM Adapter — OpenAI-compat interface

Supports Gemini, Qwen, OpenAI, Claude-via-compat, and any custom
endpoint that follows the OpenAI chat-completions API format.
Configuration via pipeline.yaml (endpoint, model, api_key_env).
"""
from __future__ import annotations

import os
import logging
import time
from typing import List, Optional, Dict, Any

logger = logging.getLogger("manga_dub.llm_adapter")

try:
    import openai
    _OPENAI_AVAILABLE = True
except ImportError:
    _OPENAI_AVAILABLE = False
    logger.info("openai package not available. LLM adapter will raise on use.")

try:
    import yaml
except ImportError:
    yaml = None  # type: ignore

import sys
sys.path.insert(0, "/home/user/omnivoice-studio/manga_dub")
from interfaces.interfaces import TranslationAdapter, Segment


class LLMAdapter(TranslationAdapter):
    """Configurable translation adapter using OpenAI-compatible endpoints.

    Reads configuration from config/pipeline.yaml:
      - endpoint_env: environment variable holding API key
      - api_base_url: endpoint URL
      - api_model: model name (e.g., gemini-pro, qwen-7b-chat)

    Supports Gemini, Qwen, OpenAI, Claude, and custom endpoints.
    """

    @classmethod
    def is_available(cls) -> tuple[bool, str]:
        if not _OPENAI_AVAILABLE:
            return False, "openai package missing (pip install openai)."
        # Check if API key is configured
        # Note: in full pipeline, key is read from environment or YAML
        # For adapter check, we just verify the package works
        return True, "Ready — Configurable LLM adapter available."

    def __init__(self, config_path: Optional[str] = None):
        self.config_path = config_path or "/home/user/omnivoice-studio/manga_dub/config/pipeline.yaml"
        self.pipeline_config = self._load_config()
        self.trans_config = self.pipeline_config.get("translation", {})
        self.api_key = self._get_api_key()
        self.client = self._init_client()
        self.timeout = self.trans_config.get("timeout_seconds", 120)
        self.max_retries = self.trans_config.get("max_retries", 3)
        self.temperature = self.trans_config.get("temperature", 0.3)

    def _load_config(self) -> Dict[str, Any]:
        if yaml is None:
            return {}
        try:
            with open(self.config_path, "r", encoding="utf-8") as f:
                return yaml.safe_load(f) or {}
        except Exception as exc:
            logger.warning("Failed to load pipeline config: %s", exc)
            return {}

    def _get_api_key(self) -> Optional[str]:
        env_var = self.trans_config.get("endpoint_env", "GEMINI_API_KEY")
        return os.environ.get(env_var)

    def _init_client(self):
        if not _OPENAI_AVAILABLE:
            return None
        try:
            import openai
            base_url = self.trans_config.get("api_base_url")
            api_key = self.api_key
            if not api_key:
                logger.warning("No API key found for LLM adapter. "
                               "Translation will fail.")
            return openai.OpenAI(
                api_key=api_key or "dummy-key-for-check",
                base_url=base_url,
                max_retries=self.max_retries,
                timeout=self.timeout,
            )
        except Exception as exc:
            logger.exception("Failed to initialize OpenAI client.")
            return None

    @retry_on_failure
    def translate(
        self,
        segments: List[Segment],
        source_lang: str = "zh",
        target_lang: str = "en",
        preserve_names: bool = True,
        preserve_emotion: bool = True,
    ) -> List[Segment]:
        if not self.client:
            raise RuntimeError(
                "LLM adapter not initialized. Check openai package and API key."
            )

        # Build translation prompt from segments
        segment_texts = [seg.text for seg in segments]
        combined_text = "\n".join(f"[{i+1}] {t}" for i, t in enumerate(segment_texts))

        # System prompt guiding translation behavior
        system_content = (
            f"You are a professional manga translator. "
            f"Translate from {source_lang} to {target_lang}. "
            f"Preserve all proper names exactly. "
            f"Preserve emotional markers and context. "
            f"Keep each numbered segment separate."
        )

        user_content = (
            f"Translate these manga dialogue/narration segments:\n\n"
            f"{combined_text}\n\n"
            f"Return ONLY the numbered translations, one per line. "
            f"Format: [1] <translated text>  [2] <translated text> ..."
        )

        translated_segments = []
        try:
            response = self.client.chat.completions.create(
                model=self.trans_config.get("api_model", "gemini-pro"),
                messages=[
                    {"role": "system", "content": system_content},
                    {"role": "user", "content": user_content},
                ],
                temperature=self.temperature,
                max_tokens=2000,
                timeout=self.timeout,
            )

            raw_output = response.choices[0].message.content
            # Parse numbered responses back into segments
            translated_texts = self._parse_translated_response(raw_output, len(segments))

            for i, seg in enumerate(segments):
                translated_text = translated_texts[i] if i < len(translated_texts) else seg.text
                translated_segments.append(
                    Segment(
                        start=seg.start,
                        end=seg.end,
                        text=translated_text,
                        confidence=seg.confidence,
                        speaker_id=seg.speaker_id,
                    )
                )

            logger.info("LLM translation completed: %d segments, model=%s",
                        len(segments), self.trans_config.get("api_model"))
            return translated_segments

        except Exception as exc:
            logger.exception("LLM translation failed.")
            # On failure, return original segments (fail-safe for pipeline continuity)
            logger.warning("Translation failed — returning original segments.")
            return segments

    def _parse_translated_response(
        self, raw_output: str, expected_count: int
    ) -> List[str]:
        """Parse LLM response back into numbered segment texts."""
        lines = raw_output.strip().splitlines()
        results = []
        for line in lines:
            line = line.strip()
            if not line:
                continue
            # Look for [number] pattern
            import re
            match = re.match(r"\[\d+\]\s*(.+)", line)
            if match:
                results.append(match.group(1).strip())
            else:
                results.append(line)
        # Pad or trim to match expected segment count
        while len(results) < expected_count:
            results.append("")
        return results[:expected_count]


# ── Retry logic extension (Phase 9 — H) ────────────────────────────────────
# Reuses existing logging patterns (logger.exception, logger.warning).
# No new error framework invented; uses Python built-in exceptions and logging.

def retry_on_failure(func, max_retries: int = 3, backoff_factor: float = 2.0):
    """Simple retry decorator for adapter methods.

    Retries on RuntimeError, ConnectionError, TimeoutError with exponential
    backoff. Preserves existing error behavior (returns original data or raises
    clear error after final retry). Uses standard library only — no new dependencies.
    """
    import time
    import functools

    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        last_exc = None
        for attempt in range(1, max_retries + 1):
            try:
                return func(*args, **kwargs)
            except (RuntimeError, ConnectionError, TimeoutError, OSError) as exc:
                last_exc = exc
                logger.warning(
                    "LLM adapter call failed (attempt %d/%d): %s",
                    attempt, max_retries, exc,
                )
                if attempt < max_retries:
                    wait_time = backoff_factor ** (attempt - 1)
                    logger.info("Retrying in %.1f seconds...", wait_time)
                    time.sleep(wait_time)
        # Final attempt failed — propagate with clear message
        raise last_exc if last_exc else RuntimeError(f"{func.__name__} failed after {max_retries} retries")
    return wrapper
