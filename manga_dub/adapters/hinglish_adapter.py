"""
Hinglish Adaptation Adapter — Separate LLM Call

Adapts translated manga segments into natural Hinglish narration.
Reads prompt template from config/prompts/hinglish_narrator.yaml.
Uses a separate LLM call (can be same endpoint or different model)
for fine-grained control over style, emotion, and narration quality.
"""
from __future__ import annotations

import os
import logging
from typing import List, Optional, Dict, Any

logger = logging.getLogger("manga_dub.hinglish_adapter")

try:
    import openai
    import yaml
    _LLM_AVAILABLE = True
except ImportError:
    _LLM_AVAILABLE = False
    openai = None  # type: ignore
    yaml = None    # type: ignore

import sys
sys.path.insert(0, "/home/user/omnivoice-studio/manga_dub")
from interfaces.interfaces import AdaptationAdapter, Segment, AdaptedSegment


class HinglishAdapter(AdaptationAdapter):
    """Adaptation adapter for natural Hinglish manga narration.

    Implements separate LLM call strategy (user-selected for better control):
      1) Translation adapter produces accurate translated segments.
      2) Hinglish adapter takes those segments and adapts style, emotion,
         and natural flow for single-narrator voice-over.
    """

    @classmethod
    def is_available(cls) -> tuple[bool, str]:
        if not _LLM_AVAILABLE:
            return False, "LLM packages (openai, yaml) missing."
        return True, "Ready — Hinglish adapter available."

    def __init__(self, prompt_path: Optional[str] = None):
        self.prompt_path = prompt_path or "/home/user/omnivoice-studio/manga_dub/config/prompts/hinglish_narrator.yaml"
        self.prompt_config = self._load_prompt_config()
        self.adapter_config = self.prompt_config.get("parameters", {})
        # Load pipeline-level adaptation config for LLM endpoint
        pipeline_path = "/home/user/omnivoice-studio/manga_dub/config/pipeline.yaml"
        self.pipeline_config = self._load_pipeline_config(pipeline_path)
        self.api_key = self._get_api_key()
        self.client = self._init_llm_client()

    def _load_prompt_config(self) -> Dict[str, Any]:
        if yaml is None:
            return {}
        try:
            with open(self.prompt_path, "r", encoding="utf-8") as f:
                return yaml.safe_load(f) or {}
        except Exception as exc:
            logger.warning("Failed to load prompt config: %s", exc)
            return {}

    def _load_pipeline_config(self, path: str) -> Dict[str, Any]:
        if yaml is None:
            return {}
        try:
            with open(path, "r", encoding="utf-8") as f:
                return yaml.safe_load(f) or {}
        except Exception:
            return {}

    def _get_api_key(self) -> Optional[str]:
        adapter_cfg = self.pipeline_config.get("adaptation", {}).get("adapter_config", {})
        env_var = adapter_cfg.get("endpoint_env", "GEMINI_API_KEY")
        return os.environ.get(env_var)

    def _init_llm_client(self):
        if not _LLM_AVAILABLE or openai is None:
            return None
        try:
            adapter_cfg = self.pipeline_config.get("adaptation", {}).get("adapter_config", {})
            base_url = adapter_cfg.get("api_base_url")
            api_key = self.api_key or "dummy"
            return openai.OpenAI(
                api_key=api_key,
                base_url=base_url,
                max_retries=3,
                timeout=adapter_cfg.get("timeout_seconds", 120),
            )
        except Exception as exc:
            logger.exception("Failed to initialize adaptation LLM client.")
            return None

    def adapt(
        self,
        segments: List[Segment],
        style_config: Optional[Dict[str, Any]] = None,
    ) -> List[AdaptedSegment]:
        if not self.client:
            logger.warning("LLM client not available for adaptation. Returning original segments.")
            # Fallback: return original segments as adapted (pipeline continues)
            return [AdaptedSegment(original=seg, adapted_text=seg.text) for seg in segments]

        # Build adaptation prompt using loaded template
        system_prompt = self.prompt_config.get("system_prompt", "")
        user_template = self.prompt_config.get("user_prompt_template", "")
        parameters = self.prompt_config.get("parameters", {})

        # Gather context from previous segments (for continuity)
        context_segments = []
        # Use previous segments in pipeline; for adapter call, pass recent context
        for i, seg in enumerate(segments):
            context_before = segments[max(0, i-3):i]
            context_text = "\n".join([s.text for s in context_before])

            # Detect emotion tags (simple heuristic from text or external markers)
            emotion_tags = self._detect_emotion_tags(seg.text)

            # Build user prompt for this segment (batch or single)
            user_content = user_template.format(
                translated_text=seg.text,
                context_segments=context_text,
                emotion_tags=", ".join(emotion_tags) if emotion_tags else "none",
                names_present="Yes"  # Simplified; could use NER
            )

            try:
                response = self.client.chat.completions.create(
                    model=self.pipeline_config.get("adaptation", {}).get("adapter_config", {}).get("api_model", "gemini-pro"),
                    messages=[
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_content},
                    ],
                    temperature=parameters.get("temperature", 0.5),
                    max_tokens=parameters.get("max_tokens_per_response", 500),
                    timeout=parameters.get("timeout_seconds", 120) if isinstance(parameters, dict) else 120,
                )
                adapted_text = response.choices[0].message.content.strip()
            except Exception as exc:
                logger.exception("Adaptation LLM call failed for segment %d.", i)
                adapted_text = seg.text  # Fallback to translated text

            context_segments.append(
                AdaptedSegment(
                    original=seg,
                    adapted_text=adapted_text,
                    emotion_tags=emotion_tags,
                )
            )

        logger.info("Hinglish adaptation completed: %d segments", len(segments))
        return context_segments

    def _detect_emotion_tags(self, text: str) -> List[str]:
        """Simple heuristic to detect emotional markers from text."""
        tags = []
        lower_text = text.lower()
        if "laugh" in lower_text or "haha" in lower_text:
            tags.append("happy")
        if "cry" in lower_text or "sad" in lower_text or "tear" in lower_text:
            tags.append("sad")
        if "angry" in lower_text or "furious" in lower_text or "rage" in lower_text:
            tags.append("angry")
        if "surprise" in lower_text or "wow" in lower_text:
            tags.append("surprised")
        return tags
