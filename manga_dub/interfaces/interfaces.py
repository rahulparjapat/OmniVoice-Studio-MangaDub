"""
Manga AI Dubbing System — Core Interfaces

All adapters must implement these abstract base classes. This keeps
the pipeline loosely coupled: ASR, Translation, Adaptation, TTS, and
Audio Processing can be replaced independently.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import List, Optional, Dict, Any
import dataclasses


# ── Shared Data Types ────────────────────────────────────────────────────

@dataclasses.dataclass
class Segment:
    """A single speech segment with original timing."""
    start: float       # Start time in seconds (from video start)
    end: float         # End time in seconds
    text: str          # Transcribed / translated text
    confidence: float = 1.0
    speaker_id: Optional[str] = None  # For future multi-speaker extension


@dataclasses.dataclass
class AdaptedSegment:
    """A segment after Hinglish adaptation."""
    original: Segment
    adapted_text: str
    emotion_tags: List[str] = dataclasses.field(default_factory=list)


# ── ASR Interface ─────────────────────────────────────────────────────────

class ASRAdapter(ABC):
    """Abstract base for speech recognition adapters.

    Implementations: WhisperAdapter (faster-whisper / WhisperX)
    """

    @classmethod
    @abstractmethod
    def is_available(cls) -> tuple[bool, str]:
        """Return (available, message)."""
        ...

    @abstractmethod
    def transcribe(
        self,
        audio_path: str,
        language: str = "zh",
        timestamp_resolution: float = 0.1,
    ) -> List[Segment]:
        """Transcribe audio file and return timestamped segments.

        Args:
            audio_path: Path to audio/video file.
            language: Source language code (ISO 639-1).
            timestamp_resolution: Minimum segment duration.

        Returns:
            List of Segment objects with start/end times.
        """
        ...


# ── Translation Interface ─────────────────────────────────────────────────

class TranslationAdapter(ABC):
    """Abstract base for LLM-based translation adapters.

    Implementations: GeminiAdapter, QwenAdapter, OpenAICompatAdapter.
    Configurable via YAML/JSON: endpoint, model, api_key_env.
    """

    @classmethod
    @abstractmethod
    def is_available(cls) -> tuple[bool, str]:
        ...

    @abstractmethod
    def translate(
        self,
        segments: List[Segment],
        source_lang: str = "zh",
        target_lang: str = "en",
        preserve_names: bool = True,
        preserve_emotion: bool = True,
    ) -> List[Segment]:
        """Translate segments. Preserve names and emotional markers.

        Returns new Segment objects (start/end preserved from original).
        """
        ...


# ── Adaptation Interface ──────────────────────────────────────────────────

class AdaptationAdapter(ABC):
    """Abstract base for Hinglish / style adaptation adapters.

    Separate from Translation to allow two-stage control:
      1) Translation (semantic accuracy)
      2) Adaptation (style, emotion, natural narration)
    """

    @classmethod
    @abstractmethod
    def is_available(cls) -> tuple[bool, str]:
        ...

    @abstractmethod
    def adapt(
        self,
        segments: List[Segment],
        style_config: Optional[Dict[str, Any]] = None,
    ) -> List[AdaptedSegment]:
        """Adapt translated segments to natural Hinglish narration.

        Args:
            segments: Translated segments from TranslationAdapter.
            style_config: Optional override from pipeline.yaml.

        Returns:
            AdaptedSegment objects with original timing preserved.
        """
        ...


# ── TTS Interface ─────────────────────────────────────────────────────────

class TTSAdapter(ABC):
    """Abstract base for text-to-speech adapters.

    Implementations: VoxCPM2Adapter (primary), OmniVoiceAdapter (fallback).
    """

    @classmethod
    @abstractmethod
    def is_available(cls) -> tuple[bool, str]:
        ...

    @property
    @abstractmethod
    def sample_rate(self) -> int:
        ...

    @abstractmethod
    def generate(
        self,
        text: str,
        voice_config: Optional[Dict[str, Any]] = None,
        output_path: Optional[str] = None,
        speed: float = 1.0,
    ) -> str:
        """Generate speech audio from text.

        Args:
            text: Input text (Hinglish or other language).
            voice_config: Voice parameters (pitch, gender, age, emotion).
            output_path: If provided, save audio to this path and return path.
            speed: Speech rate multiplier (0.5 = half speed, 2.0 = double).

        Returns:
            Path to generated audio file.
        """
        ...


# ── Audio Processor Interface ─────────────────────────────────────────────

class AudioProcessor(ABC):
    """Abstract base for audio merging, normalization, and export.

    Handles merging chunk-level audio, aligning with timestamps,
    producing final video with replaced audio track.
    """

    @classmethod
    @abstractmethod
    def is_available(cls) -> tuple[bool, str]:
        ...

    @abstractmethod
    def merge_segments(
        self,
        audio_paths: List[str],
        segment_timings: List[tuple[float, float]],  # (start, end)
        output_path: str,
        output_format: str = "mp4",
        crossfade_ms: int = 50,
        subtitle_path: Optional[str] = None,
    ) -> str:
        """Merge audio segments with original video timing.

        Args:
            audio_paths: List of per-segment audio files.
            segment_timings: Original video timing for each segment.
            output_path: Final output file path.
            output_format: "mp4" for video, "wav" or "mp3" for audio-only.
            crossfade_ms: Crossfade duration between chunks.
            subtitle_path: Optional path to save subtitle file.

        Returns:
            Path to merged output file.
        """
        ...

    @abstractmethod
    def normalize_audio(self, audio_path: str, target_loudness_db: float = -14.0) -> str:
        """Normalize audio loudness. Returns path to normalized file."""
        ...
