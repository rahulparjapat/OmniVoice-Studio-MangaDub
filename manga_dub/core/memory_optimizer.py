"""
Memory Optimizer — GPU Memory Management for Pipeline

Monitors GPU usage, adjusts batch size, and unloads models between
stages to stay within configured memory limits.
"""
from __future__ import annotations

import os
import logging
from typing import Optional

logger = logging.getLogger("manga_dub.memory_optimizer")

try:
    import torch
    import psutil
    _TORCH_AVAILABLE = True
except ImportError:
    _TORCH_AVAILABLE = False


class MemoryOptimizer:
    """Monitor and manage GPU memory during pipeline execution."""

    def __init__(self, max_memory_gb: float = 8.0, auto_scale: bool = True):
        self.max_memory_bytes = max_memory_gb * (1024 ** 3)
        self.auto_scale = auto_scale
        self.current_batch_size = 4  # Default; adjusted based on memory

    def get_gpu_memory_usage(self) -> Optional[int]:
        """Return current GPU memory usage in bytes, or None if unavailable."""
        if not _TORCH_AVAILABLE or not torch.cuda.is_available():
            return None
        try:
            return torch.cuda.memory_allocated()
        except Exception:
            return None

    def check_memory(self) -> bool:
        """Check if current usage exceeds limit. Return True if within limits."""
        usage = self.get_gpu_memory_usage()
        if usage is None:
            return True  # No GPU monitoring available; assume safe
        safe = usage < self.max_memory_bytes
        if not safe:
            logger.warning("GPU memory usage (%.2f GB) exceeds limit (%.2f GB)",
                           usage / (1024**3), self.max_memory_bytes / (1024**3))
        return safe

    def adjust_batch_size(self, current_size: int) -> int:
        """Reduce batch size if memory is tight."""
        if not self.auto_scale:
            return current_size
        if not self.check_memory():
            new_size = max(1, current_size // 2)
            logger.info("Reducing batch size: %d → %d (memory optimization)",
                        current_size, new_size)
            self.current_batch_size = new_size
            return new_size
        return current_size

    def clear_cache(self) -> None:
        """Clear PyTorch CUDA cache between pipeline stages."""
        if _TORCH_AVAILABLE and torch.cuda.is_available():
            try:
                torch.cuda.empty_cache()
                logger.info("CUDA cache cleared (memory optimization).")
            except Exception as exc:
                logger.warning("Failed to clear CUDA cache: %s", exc)
