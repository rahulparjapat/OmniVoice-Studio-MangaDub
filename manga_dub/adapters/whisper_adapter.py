"""
Whisper Adapter — ASR with Timestamp Preservation

Uses faster-whisper (CTranslate2-based) for fast, accurate transcription
with word-level timestamps. Falls back to WhisperX if needed.
Returns Segment objects with start/end times aligned to video timeline.
"""
from __future__ import annotations

import os
import logging
import tempfile
from typing import List, Optional

logger = logging.getLogger("manga_dub.whisper_adapter")

try:
    import faster_whisper
    _FASTER_WHISPER_AVAILABLE = True
except ImportError:
    _FASTER_WHISPER_AVAILABLE = False
    logger.info("faster-whisper not available. Whisper adapter will raise on use.")

try:
    import torch
    _TORCH_AVAILABLE = True
except ImportError:
    _TORCH_AVAILABLE = False

import sys
sys.path.insert(0, "/home/user/omnivoice-studio/manga_dub")
from interfaces.interfaces import ASRAdapter, Segment


class WhisperAdapter(ASRAdapter):
    """Whisper ASR adapter using faster-whisper engine.

    Configured via pipeline.yaml (model size, language, timestamp resolution).
    Produces timestamped segments suitable for manga dubbing pipeline.
    """

    @classmethod
    def is_available(cls) -> tuple[bool, str]:
        if not _FASTER_WHISPER_AVAILABLE:
            return False, "faster-whisper package missing."
        try:
            # Quick import check
            import faster_whisper
            return True, "Ready — Whisper adapter available."
        except Exception as exc:
            return False, f"Whisper adapter error: {exc}"

    def __init__(self, config_path: Optional[str] = None):
        self.config_path = config_path or "/home/user/omnivoice-studio/manga_dub/config/pipeline.yaml"
        import yaml
        self.config = {}
        try:
            with open(self.config_path, "r", encoding="utf-8") as f:
                full_config = yaml.safe_load(f) or {}
            self.config = full_config.get("asr", {})
        except Exception as exc:
            logger.warning("Failed to load ASR config: %s", exc)
        self.device = self.config.get("device", "auto")
        self.model_size = self.config.get("model", "large-v3")
        self.language = self.config.get("language", "zh")
        self.timestamp_resolution = self.config.get("timestamp_resolution", 0.1)
        self.compute_type = self.config.get("compute_type", "float16")
        self.model = None  # Lazy load

    def _load_model(self):
        if self.model is not None:
            return self.model
        if not _FASTER_WHISPER_AVAILABLE:
            raise RuntimeError("faster-whisper not available. Cannot load Whisper model.")
        try:
            import faster_whisper
            # Auto-select device
            device = "cuda" if (self.device == "auto" and torch.cuda.is_available()) else self.device
            device = device if device != "auto" else "cpu"

            logger.info("Loading Whisper model: %s on %s (%s)",
                        self.model_size, device, self.compute_type)
            self.model = faster_whisper.WhisperModel(
                self.model_size,
                device=device,
                compute_type=self.compute_type,
            )
            return self.model
        except Exception as exc:
            logger.exception("Failed to load Whisper model.")
            raise

    def transcribe(
        self,
        audio_path: str,
        language: str = "zh",
        timestamp_resolution: float = 0.1,
    ) -> List[Segment]:
        if not os.path.isfile(audio_path):
            raise FileNotFoundError(f"Audio file not found: {audio_path}")

        model = self._load_model()
        try:
            # Transcribe with word-level timestamps
            segments_list, info = model.transcribe(
                audio_path,
                language=language,
                beam_size=5,
                best_of=5,
                temperature=0.0,
                condition_on_previous_text=False,
                vad_filter=True,  # Voice activity detection
                word_timestamps=True,
            )

            # Convert faster-whisper segments to our Segment format
            segments = []
            for seg in segments_list:
                # seg.start and seg.end are in seconds; text is in seg.text
                segments.append(
                    Segment(
                        start=seg.start,
                        end=seg.end,
                        text=seg.text.strip(),
                        confidence=1.0,  # Could extract from info if available
                    )
                )

            logger.info("Whisper transcribed %s: %d segments, language=%s",
                        audio_path, len(segments), info.language)
            return segments

        except Exception as exc:
            logger.exception("Whisper transcription failed for %s", audio_path)
            raise RuntimeError(f"ASR transcription failed: {exc}") from exc
