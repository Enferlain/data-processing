"""Danbooru-family metadata adapter."""

from .adapter import DanbooruAdapter
from .config import (
    AIBOORU,
    DANBOORU,
    SHARKGONE,
)
from .credentials import DanbooruCredentials

__all__ = [
    "AIBOORU",
    "DANBOORU",
    "SHARKGONE",
    "DanbooruAdapter",
    "DanbooruCredentials",
]
