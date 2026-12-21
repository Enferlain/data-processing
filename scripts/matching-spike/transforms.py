"""Bounded, deterministic image transformations for the matching-spike harness.

Shared by the network fetcher (``fetch.py`` derives synthetic fixtures from
fetched originals) and the offline corpus builder (``corpus_manifest.py``
derives them from CAS-resident verified assets) — one implementation, no
fork.  Research tooling only; nothing here belongs to the catalog package.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance


def derived_suffix(transform: str, source: Path) -> str:
    if transform == "transcode_jpeg":
        return ".jpg"
    if transform == "transcode_webp":
        return ".webp"
    return source.suffix.lower()


def apply_transform(source: Path, target: Path, transform: str) -> None:
    """Apply one bounded, deterministic transformation to an original."""

    with Image.open(source) as image:
        image.seek(0)
        rgb = image.convert("RGB")
        width, height = rgb.size
        if transform == "crop_center":
            derived = rgb.crop(
                (
                    int(width * 0.2),
                    int(height * 0.2),
                    int(width * 0.8),
                    int(height * 0.8),
                )
            )
        elif transform == "crop_corner":
            derived = rgb.crop((0, 0, max(1, int(width * 0.4)), max(1, int(height * 0.4))))
        elif transform == "text_overlay":
            derived = rgb.copy()
            draw = ImageDraw.Draw(derived)
            bar_top = int(height * 0.88)
            draw.rectangle((0, bar_top, width, height), fill=(245, 245, 245))
            draw.text((int(width * 0.04), bar_top + max(1, (height - bar_top) // 4)), "SAMPLE")
        elif transform == "color_adjust":
            derived = ImageEnhance.Brightness(ImageEnhance.Contrast(rgb).enhance(1.3)).enhance(1.15)
        elif transform == "censor_bars":
            derived = rgb.copy()
            draw = ImageDraw.Draw(derived)
            for fraction in (0.30, 0.50, 0.70):
                top = int(height * fraction)
                draw.rectangle((0, top, width, top + max(1, int(height * 0.06))), fill=(0, 0, 0))
        elif transform == "transcode_jpeg":
            derived = rgb
        elif transform == "transcode_webp":
            rgb.save(target, "WEBP", quality=80)
            return
        else:  # pragma: no cover - guarded by the callers' allowlists
            raise ValueError(f"unknown transform: {transform}")
        if target.suffix.lower() == ".jpg":
            derived.save(target, "JPEG", quality=95)
        else:
            derived.save(target)
