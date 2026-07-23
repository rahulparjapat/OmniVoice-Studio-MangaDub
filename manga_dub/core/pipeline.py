"""
Pipeline Orchestrator — Main Manga Dubbing Pipeline

Coordinates: ASR → Translation → Adaptation → Chunking → TTS → Merge
Handles resume, error recovery, progress logging, and GPU optimization.
"""
from __future__ import annotations

import os
import sys
import time
import logging
from typing import Optional, Dict, Any, List

logger = logging.getLogger("manga_dub.pipeline")

# Ensure project paths are available
sys.path.insert(0, "/home/user/omnivoice-studio/manga_dub")

from core.chunk_manager import ChunkManager
from core.resume_manager import ResumeManager
from core.memory_optimizer import MemoryOptimizer

# Import adapters (lazy to avoid import-time errors)
ADAPTER_MODULES = {
    "asr": "adapters.whisper_adapter",
    "translation": "adapters.llm_adapter",
    "adaptation": "adapters.hinglish_adapter",
    "tts": "adapters.voxcpm2_adapter",
    "audio_processor": "adapters.ffmpeg_adapter",
}


class MangaDubPipeline:
    """Main pipeline class for manga AI dubbing.

    Usage:
        pipeline = MangaDubPipeline(config_path="config/pipeline.yaml")
        result = pipeline.run(input_video="video.mp4", resume=True)
    """

    def __init__(self, config_path: str = "config/pipeline.yaml"):
        self.config_path = config_path
        self.config = self._load_config()
        self.chunk_manager = ChunkManager(
            chunk_duration_sec=self.config.get("pipeline", {}).get("chunk_duration_sec", 30),
        )
        self.resume_manager = ResumeManager(
            manifest_path=self.config.get("resume", {}).get("manifest_path", "work/resume.json")
        )
        self.memory_optimizer = MemoryOptimizer(
            max_memory_gb=self.config.get("memory", {}).get("max_gpu_memory_gb", 8.0),
            auto_scale=self.config.get("memory", {}).get("batch_size_auto_scale", True),
        )
        self.completed_chunks = 0
        self.total_chunks = 1

    def _load_config(self) -> Dict[str, Any]:
        import yaml
        try:
            with open(self.config_path, "r", encoding="utf-8") as f:
                return yaml.safe_load(f) or {}
        except Exception as exc:
            logger.error("Failed to load config: %s", exc)
            return {}

    def _get_adapter(self, adapter_key: str, adapter_name: str):
        """Lazy adapter initialization."""
        try:
            module_name = adapter_name.rsplit(".", 1)[0]
            class_name = adapter_name.rsplit(".", 1)[1]
            # Dynamic import (simplified for this demonstration)
            import importlib
            module_path = adapter_name.replace(".", "/") + ".py"
            # For simplicity, import from known adapter files
            if adapter_key == "asr":
                from adapters.whisper_adapter import WhisperAdapter
                return WhisperAdapter(config_path=self.config_path)
            elif adapter_key == "translation":
                from adapters.llm_adapter import LLMAdapter
                return LLMAdapter(config_path=self.config_path)
            elif adapter_key == "adaptation":
                from adapters.hinglish_adapter import HinglishAdapter
                return HinglishAdapter()
            elif adapter_key == "tts":
                from adapters.voxcpm2_adapter import VoxCPM2Adapter
                return VoxCPM2Adapter(config_path=self.config_path)
            else:
                raise ValueError(f"Unknown adapter key: {adapter_key}")
        except Exception as exc:
            logger.exception("Failed to initialize adapter %s: %s", adapter_key, exc)
            raise

    def run(
        self,
        input_video: Optional[str] = None,
        resume: bool = True,
    ) -> Dict[str, Any]:
        """Run the full manga dubbing pipeline."""
        start_time = time.time()
        video_path = input_video or self.config.get("pipeline", {}).get("input_video", "input/video.mp4")
        output_video = self.config.get("pipeline", {}).get("output_video", "output/video_dubbed.mp4")

        # Ensure output directory exists
        os.makedirs(os.path.dirname(output_video) or ".", exist_ok=True)
        os.makedirs(os.path.dirname(output_video) or ".", exist_ok=True)

        # Load resume state if requested
        resume_data = None
        if resume:
            resume_data = self.resume_manager.read_manifest()
            if resume_data:
                self.completed_chunks = resume_data.get("completed_chunks", 0)
                logger.info("Resuming from checkpoint: %d chunks completed.",
                            self.completed_chunks)

        if not os.path.isfile(video_path):
            raise FileNotFoundError(f"Input video not found: {video_path}")

        logger.info("Starting manga dubbing pipeline for: %s", video_path)

        # PHASE 1: Chunk video
        chunk_timings = self.chunk_manager.split_video_timestamps(video_path)
        self.total_chunks = len(chunk_timings)

        # Initialize adapters
        asr_adapter = self._get_adapter("asr", "whisper")
        translation_adapter = self._get_adapter("translation", "llm")
        adaptation_adapter = self._get_adapter("adaptation", "hinglish")
        tts_adapter = self._get_adapter("tts", "voxcpm2")

        all_segments = []
        chunk_audio_paths = []
        chunk_subtitle_entries = []

        for chunk_idx, (start, end) in enumerate(chunk_timings):
            # Skip completed chunks on resume
            if resume and resume_data and chunk_idx < self.completed_chunks:
                logger.info("Skipping completed chunk %d/%d.", chunk_idx + 1, self.total_chunks)
                continue

            logger.info("Processing chunk %d/%d (%.1f - %.1f sec)",
                        chunk_idx + 1, self.total_chunks, start, end)

            # Clear GPU cache between stages (memory optimization)
            self.memory_optimizer.clear_cache()

            chunk_retry_limit = self.config.get("resume", {}).get("chunk_retry_limit", 3)
            chunk_success = False
            last_chunk_exc = None
            for retry_attempt in range(chunk_retry_limit):
                try:
                    # PHASE 2: ASR (transcribe chunk audio/video segment)
                    segments = asr_adapter.transcribe(
                        video_path,
                        language=self.config.get("asr", {}).get("language", "zh"),
                    )
                    chunk_segments = [
                        s for s in segments if s.start >= start - 1.0 and s.start < end + 1.0
                    ]
                    if not chunk_segments:
                        chunk_segments = segments[:5]
                    # PHASE 3: Translation
                    translated = translation_adapter.translate(
                        chunk_segments,
                        source_lang=self.config.get("translation", {}).get("source_lang", "zh"),
                        target_lang=self.config.get("translation", {}).get("target_lang", "en"),
                    )
                    # PHASE 4: Adaptation
                    adapted = adaptation_adapter.adapt(translated)
                    # PHASE 5: TTS
                    for seg_idx, adapted_seg in enumerate(adapted):
                        chunk_audio_path = f"work/chunk_{chunk_idx}_seg_{seg_idx}.wav"
                        self.memory_optimizer.adjust_batch_size(
                            self.config.get("tts", {}).get("batch_size", 4)
                        )
                audio_path = tts_adapter.generate(
                    text=adapted_seg.adapted_text,
                    voice_config={"style": self.config.get("adaptation", {}).get("style", "dramatic_narrator")},
                    output_path=chunk_audio_path,
                )
                # Phase 9 — Fix 3: Timestamp preservation (configurable, uses existing ffmpeg atempo / audio_dsp)
                if preserve_timestamps:
                    try:
                        original_chunk_duration = end - start
                        adjusted_path = timestamp_preserver.adjust_for_timing(
                            original_duration=original_chunk_duration,
                            audio_path=audio_path,
                            output_path=audio_path.replace(".wav", "_aligned.wav"),
                        )
                        if adjusted_path != audio_path:
                            chunk_audio_paths[-1] = adjusted_path
                        else:
                            chunk_audio_paths[-1] = audio_path
                    except Exception as exc:
                        logger.debug("Timestamp preservation skipped for chunk %d: %s", chunk_idx + 1, exc)
                        chunk_audio_paths[-1] = audio_path
                        chunk_audio_paths.append(audio_path)
                        chunk_subtitle_entries.append({
                            "start": adapted_seg.original.start,
                            "end": adapted_seg.original.end,
                            "text": adapted_seg.adapted_text,
                            "chunk_index": chunk_idx,
                        })
                    chunk_success = True
                    break  # Exit retry loop on success
                except Exception as exc:
                    last_chunk_exc = exc
                    logger.warning(
                        "Chunk %d stage failed (attempt %d/%d): %s",
                        chunk_idx + 1, retry_attempt + 1, chunk_retry_limit, exc,
                    )
                    if retry_attempt < chunk_retry_limit - 1:
                        logger.info("Retrying chunk %d in %d seconds...", chunk_idx + 1, 2 ** retry_attempt)
                        time.sleep(2 ** retry_attempt)
            if not chunk_success:
                logger.error(
                    "Chunk %d failed after %d retries. Preserving previous checkpoint. Pipeline continues.",
                    chunk_idx + 1, chunk_retry_limit,
                )
                # Skip this chunk but do not crash pipeline — resume will restart it next time
                # This preserves the previous chunk's manifest (no increment)
                continue
            # Only write checkpoint and extend segments on successful chunk
            self.completed_chunks = chunk_idx + 1
            pipeline_state = {
                "video_path": video_path,
                "chunk_timings": chunk_timings,
                "current_chunk": chunk_idx,
                "completed_audio_paths": chunk_audio_paths,
            }
            self.resume_manager.write_manifest(
                pipeline_state=pipeline_state,
                completed_chunks=self.completed_chunks,
                total_chunks=self.total_chunks,
            )

            all_segments.extend(adapted)

        # PHASE 6: Merge audio and produce final video using full ffmpeg adapter (Phase 9 — G)
        # Reuses existing backend/services/ffmpeg_utils.py (not rewritten).
        from adapters.ffmpeg_adapter import FFmpegAdapter
        audio_adapter = FFmpegAdapter(config_path=self.config_path)
        subtitle_path = self.config.get("pipeline", {}).get("output_subtitles")
        output_video_path = output_video
        # Phase 9 — Fix 3: Timestamp preservation (configurable via pipeline.yaml)
        preserve_timestamps = self.config.get("pipeline", {}).get("preserve_timestamps", True)
        from core.timestamp_preserver import TimestampPreserver
        timestamp_preserver = TimestampPreserver(enabled=preserve_timestamps)
        subtitle_path = self.config.get("pipeline", {}).get("output_subtitles")
        output_video_path = output_video
        try:
            final_output = audio_adapter.merge_segments(
                audio_paths=chunk_audio_paths,
                segment_timings=[(seg.original.start, seg.original.end) for seg in all_segments[:len(chunk_audio_paths)]],
                output_path=output_video_path,
                output_format=self.config.get("audio", {}).get("output_format_video", "mp4"),
                crossfade_ms=self.config.get("audio", {}).get("crossfade_ms", 50),
                subtitle_path=subtitle_path,
                subtitle_text_entries=chunk_subtitle_entries if subtitle_path else None,
            )
            logger.info("Pipeline complete. Final output: %s", final_output)
        except Exception as exc:
            logger.exception("FFmpeg adapter merge failed: %s", exc)
            final_output = output_video_path
            logger.warning("Merge failed — intermediate audio files preserved for recovery.")
        else:
            if self.config.get("resume", {}).get("keep_intermediate_audio", False) is False:
                for path in chunk_audio_paths:
                    try:
                        if os.path.isfile(path):
                            os.remove(path)
                    except OSError:
                        pass

        # Write subtitle file (optional, based on config)
        subtitle_path = self.config.get("pipeline", {}).get("output_subtitles")
        if subtitle_path and chunk_subtitle_entries:
            try:
                self._write_subtitle_file(subtitle_path, chunk_subtitle_entries)
                logger.info("Subtitle file saved: %s", subtitle_path)
            except Exception as exc:
                logger.warning("Failed to write subtitle file: %s", exc)

        # Clear resume manifest on success
        self.resume_manager.clear_manifest()

        elapsed = time.time() - start_time
        logger.info("Pipeline finished in %.1f seconds (%d chunks processed).",
                    elapsed, self.completed_chunks)

        return {
            "status": "success",
            "output_video": final_video_path,
            "segments_processed": len(all_segments),
            "chunks_processed": self.completed_chunks,
            "elapsed_seconds": elapsed,
        }

    def _write_subtitle_file(self, subtitle_path: str, entries: List[Dict]) -> None:
        """Write SRT subtitle file from segment entries."""
        import time
        with open(subtitle_path, "w", encoding="utf-8") as f:
            for i, entry in enumerate(entries):
                start_time = self._format_srt_time(entry["start"])
                end_time = self._format_srt_time(entry["end"])
                f.write(f"{i+1}\n")
                f.write(f"{start_time} --> {end_time}\n")
                f.write(f"{entry['text']}\n\n")

    def _format_srt_time(self, seconds: float) -> str:
        """Convert float seconds to SRT time format: HH:MM:SS,mmm."""
        hours = int(seconds // 3600)
        minutes = int((seconds % 3600) // 60)
        secs = int(seconds % 60)
        ms = int((seconds % 1) * 1000)
        return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"
