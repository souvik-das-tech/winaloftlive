"""Cross-cutting parts: the UI Automation thread and safe web requests."""

from winaloftlive.infrastructure.security import safe_get, validate_url
from winaloftlive.infrastructure.thread_affinity import run_uia_affine

__all__ = ["run_uia_affine", "safe_get", "validate_url"]
