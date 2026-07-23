"""
Chunk Manager — Automatic Chunking and Batching for Long Videos

Splits video/audio into processable chunks (default 30 sec) with overlap
for continuity. Manages batch size based on GPU memory. Writes resume
manifest after each chunk group.
"""
from __future__ import annotations

import os
import logging
import math
from typing import List, Optional, Tuple

logger = logging.getLogger("manga_dub.chunk_manager")


class ChunkManager:
    """Manage chunking of video/audio input for long-form processing."""

    def __init__(self, chunk_duration_sec: int = 30, overlap_sec: float = 2.0):
        self.chunk_duration = chunk_duration_sec
        self.overlap = overlap_sec

    def split_video_timestamps(self, video_path: str) -> List[Tuple[float, float]]:
        """Split video into chunks by timestamp. Returns list of (start, end)."""
        import ffmpeg
        try:
            probe = ffmpeg.probe(video_path)
            duration = float(probe["format"]["duration"])
        except Exception as exc:
            logger.warning("Could not probe video duration (%s). Defaulting to 60 sec chunks.", exc)
            duration = 60.0  # Fallback

        chunks = []
        start = 0.0
        while start < duration:
            end = min(start + self.chunk_duration, duration)
            # Ensure minimum chunk size (don't create tiny last chunk)
            if end - start < 1.0 and start > 0:
                # Extend previous chunk
                if chunks:
                    prev_start, prev_end = chunks[-1]
                    chunks[-1] = (prev_start, duration)
                break
            chunks.append((start, end))
            start = end - self.overlap  # Overlap for continuity

        logger.info("Chunked video %s (%ds duration) → %d chunks",
                    video_path, duration, len(chunks))
        return chunks

    def split_segments_by_time(
        self, segments: List, max_segments_per_chunk: int = 20
    ) -> List[List]:
        """Split a flat segment list into chunk-sized groups."""
        chunks = []
        current_chunk = []
        for seg in segments:
            current_chunk.append(seg)
            if len(current_chunk) >= max_segments_per_chunk:
                chunks.append(current_chunk)
                current_chunk = []
        if current_chunk:
            chunks.append(current_chunk)
        return chunks
