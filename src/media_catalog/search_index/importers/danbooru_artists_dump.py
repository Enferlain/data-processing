"""Danbooru public artists dump → lookup-v1 artist projection (offline import).

Bead data-processing-bsf, change add-danbooru-artists-index.  The audit
measured identifier-index coverage at 0.5% largely because the index existed
only for e621; danbooru is the corpus's dominant matcher.  The chosen source
is the danbooru public dump (the canonical ``gs://danbooru_public`` /
BigQuery ``danbooru1.danbooru_public`` export or a mirror thereof): an
archive or directory carrying ``artists.json`` and ``artist_urls.json``,
each JSONL, joined by artist id.  Verified against the HF mirror snapshot:
384,151 artists, 1,709,242 URLs (543,226 twitter/x, 527,779 pixiv).

The projection is byte-compatible with the e621 artists exporter's — same
``artist_entries``/``artist_names``/``artist_urls`` tables, same URL
canonicalization, same scope/revision semantics — so discovery's
``artist_identifier`` steps and the index lifecycle (register, refresh,
freshness-driven replanning) work unchanged.  The snapshot revision hashes
the dump CONTENT (both JSONL files), not the archive bytes, so a
re-compressed identical dump is not a new revision.
"""

from __future__ import annotations

import hashlib
import json
import sys
import tarfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from media_catalog.search_index.importers.e621_export import (
    PROGRESS_INTERVAL_ROWS,
    ImportResult,
    canonical_export_url,
)
from media_catalog.search_index.projection import ProjectionBuilder

BUILDER_VERSION = "danbooru-public-artists-v1"

CAPABILITY = "artist_identifier"

_ARTISTS_MEMBER = "artists.json"
_URLS_MEMBER = "artist_urls.json"


@dataclass(frozen=True, slots=True)
class DanbooruArtistsImportResult(ImportResult):
    url_count: int = 0


def _jsonl_rows(handle: Any, name: str) -> Iterator[dict[str, Any]]:
    for number, line in enumerate(handle, start=1):
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except ValueError as error:
            raise ValueError(f"{name} line {number} is not JSON: {error}") from error
        if not isinstance(row, dict):
            raise ValueError(f"{name} line {number} is not a JSON object")
        yield row


def _digest_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _dump_sources(artifact: Path) -> tuple[Path, Path, str]:
    """Resolve (artists.json path, artist_urls.json path, content digest).

    A directory carries the two JSONL files directly; a tar.xz archive is
    extracted beside it.  The digest hashes the CONTENT (both files), so
    re-compressing an identical dump is not a new revision.
    """
    if artifact.is_dir():
        artists = artifact / _ARTISTS_MEMBER
        urls = artifact / _URLS_MEMBER
        if not artists.is_file() or not urls.is_file():
            raise ValueError(f"dump directory is missing {_ARTISTS_MEMBER} or {_URLS_MEMBER}")
        digest = hashlib.sha256(
            (_digest_file(artists) + "\n" + _digest_file(urls)).encode()
        ).hexdigest()
        return artists, urls, digest
    if artifact.is_file():
        if not artifact.name.endswith(".tar.xz"):
            raise ValueError(
                "danbooru artists artifact must be a .tar.xz dump or a directory"
                f" carrying {_ARTISTS_MEMBER} and {_URLS_MEMBER}"
            )
        extracted = artifact.with_name(artifact.name[: -len(".tar.xz")])
        if not (extracted / _ARTISTS_MEMBER).is_file() or not (extracted / _URLS_MEMBER).is_file():
            extracted.mkdir(parents=True, exist_ok=True)
            with tarfile.open(artifact, "r:xz") as archive:
                archive.extractall(extracted, filter="data")
        return _dump_sources(extracted)
    raise ValueError(f"artifact does not exist: {artifact.name}")


def import_danbooru_artists_dump(
    artifact: Path,
    *,
    destination: Path,
    checksum: str | None = None,
    max_records: int | None = None,
) -> DanbooruArtistsImportResult:
    """Build an artist-entry projection from a danbooru public dump."""
    artifact = Path(artifact)
    if max_records is not None and max_records < 1:
        raise ValueError("max_records must be positive")
    artists_path, urls_path, digest = _dump_sources(artifact)
    if checksum is not None and digest != checksum.strip().lower():
        raise ValueError(
            f"artifact content checksum mismatch: expected {checksum.strip().lower()[:16]}…,"
            f" computed {digest[:16]}…"
        )
    destination.parent.mkdir(parents=True, exist_ok=True)

    truncated = False
    builder: ProjectionBuilder | None = None
    url_count = 0
    try:
        builder = ProjectionBuilder(
            provider="danbooru",
            destination=destination,
            artifact_path=Path(artifact),
            artifact_digest=digest,
            snapshot_revision=f"{digest[:12]}-{BUILDER_VERSION}-pending",
            builder_version=BUILDER_VERSION,
            capabilities=(CAPABILITY,),
            count_table="artist_entries",
            artist_schema=True,
        )
        # URL rows are grouped per artist first: add_artist replaces an
        # entry's children wholesale, so each entry gets its full URL set at
        # once (1.7M rows in the real dump — one pass, grouped in memory).
        urls_by_artist: dict[int, list[tuple[str, int]]] = {}
        with urls_path.open("r", encoding="utf-8") as handle:
            for row in _jsonl_rows(handle, _URLS_MEMBER):
                raw = row.get("url")
                if not isinstance(raw, str) or not raw.strip():
                    continue
                artist_id = row.get("artist_id")
                if not isinstance(artist_id, int):
                    continue
                active = 1 if row.get("is_active") is not False else 0
                urls_by_artist.setdefault(artist_id, []).append((canonical_export_url(raw), active))
        with artists_path.open("r", encoding="utf-8") as handle:
            for index, row in enumerate(_jsonl_rows(handle, _ARTISTS_MEMBER)):
                if max_records is not None and index >= max_records:
                    truncated = True
                    break
                if index and index % PROGRESS_INTERVAL_ROWS == 0:
                    print(f"danbooru artists dump: imported {index:,} entries…", file=sys.stderr)
                artist_id = row.get("id")
                name = row.get("name")
                if not isinstance(artist_id, int) or not isinstance(name, str) or not name:
                    continue
                other_names = row.get("other_names")
                other = tuple(other_names) if isinstance(other_names, list) else ()
                group_name = row.get("group_name")
                urls = urls_by_artist.pop(artist_id, [])
                url_count += len(urls)
                group = group_name if isinstance(group_name, str) and group_name else None
                updated = row.get("updated_at")
                builder.add_artist(
                    artist_id=artist_id,
                    name=name,
                    group_name=group,
                    is_active=0 if row.get("is_deleted") is True else 1,
                    updated_at=updated if isinstance(updated, str) else None,
                    other_names=other,
                    urls=urls,
                )
        assert builder is not None
        scope_value = f"head{max_records}" if truncated else "full"
        result = DanbooruArtistsImportResult(
            projection_path=builder.commit(scope=scope_value),
            snapshot_revision=builder.snapshot_revision,
            record_count=builder.record_count or 0,
            artifact_digest=digest,
            artifact_path=str(artifact),
            scope=scope_value,
            columns_absent=(),
            url_count=url_count,
        )
    except BaseException:
        if builder is not None:
            builder.discard()
        raise
    return result
