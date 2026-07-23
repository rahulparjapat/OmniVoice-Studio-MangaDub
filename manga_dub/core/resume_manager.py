"""
Resume Manager — Durable Resume from Interruption

Writes checkpoint manifest to work/resume.json after each chunk group.
Allows pipeline to resume from last completed chunk instead of restarting.
"""
from __future__ import annotations

import json
import os
import time
from typing import Optional, Dict, Any, List

logger = __import__("logging").getLogger("manga_dub.resume_manager")


class ResumeManager:
    """Durable resume manager for manga dubbing pipeline."""

    MANIFEST_VERSION = 1
    MANIFEST_FILE = "resume.json"

    def __init__(self, manifest_path: str = "work/resume.json"):
        self.manifest_path = manifest_path
        self.manifest_dir = os.path.dirname(manifest_path)
        if self.manifest_dir:
            os.makedirs(self.manifest_dir, exist_ok=True)

    def write_manifest(
        self,
        pipeline_state: Dict[str, Any],
        completed_chunks: int = 0,
        total_chunks: int = 1,
        completed_segments: Optional[List[str]] = None,
    ) -> str:
        """Write durable manifest file with optional per-segment checkpointing.

        Phase 9 — J: Partial chunk resume supports segment-level tracking.
        completed_segments is a list of completed audio file paths (e.g.,
        ["work/chunk_0_seg_0.wav", ...]) so interrupted chunks can resume
        from the last completed segment rather than restarting from scratch.
        """
        manifest = {
            "version": self.MANIFEST_VERSION,
            "timestamp": time.time(),
            "pipeline_state": pipeline_state,
            "completed_chunks": completed_chunks,
            "total_chunks": total_chunks,
            "progress_percent": round((completed_chunks / max(total_chunks, 1)) * 100, 2),
            # Phase 9 — J extension: segment-level checkpointing
            "completed_segments": completed_segments or [],
            "segment_checkpoint_enabled": completed_segments is not None,
        }
        # Atomic write: write to temp, then rename
        temp_path = self.manifest_path + ".tmp"
        try:
            with open(temp_path, "w", encoding="utf-8") as f:
                json.dump(manifest, f, indent=2, ensure_ascii=False)
            os.replace(temp_path, self.manifest_path)
            logger.info("Resume manifest written: %d/%d chunks (%0.1f%%)",
                        completed_chunks, total_chunks,
                        manifest["progress_percent"])
        except Exception as exc:
            logger.exception("Failed to write resume manifest: %s", exc)
        return self.manifest_path

    def read_manifest(self) -> Optional[Dict[str, Any]]:
        """Read resume manifest, or None if missing/invalid."""
        if not os.path.isfile(self.manifest_path):
            return None
        try:
            with open(self.manifest_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict) or data.get("version") != self.MANIFEST_VERSION:
                return None
            return data
        except Exception:
            return None

    def clear_manifest(self) -> None:
        """Clear manifest when pipeline completes successfully."""
        try:
            if os.path.isfile(self.manifest_path):
                os.remove(self.manifest_path)
                logger.info("Resume manifest cleared (pipeline complete).")
        except OSError:
            pass
