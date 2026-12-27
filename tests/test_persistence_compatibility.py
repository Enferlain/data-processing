from __future__ import annotations

import dataclasses
import hashlib
import inspect
import typing
from pathlib import Path

import pytest

import media_catalog.records as records
from media_catalog.database import CatalogDatabase
from media_catalog.persistence.writer import CatalogWriter
from media_catalog.records import (
    AccountRecord,
    AssetRecord,
    LinkOccurrence,
    ManagedRootRecord,
    MediaOccurrenceRecord,
    PostRecord,
    RawRecord,
)

# AttributionRecord gained the optional provider_tag_id field for
# provider-declared tag links.
# CandidateLookupRunRecord gained the optional seed_hash_id field for bare
# operator-supplied MD5 lookup anchors.
RECORD_SIGNATURE_DIGEST = "6e6dc2965b25c359ae46b0ae3f88d1b8d34c1a3095de5f67f5a88a51002fd0f9"
RECORD_PUBLIC_NAMES_DIGEST = "db8ca57ab43cfe1b9648c86d8f366ce812d1af1f2a91b2f131756d9c314d6dfc"
WRITER_SIGNATURE_DIGEST = "ab79afd492cf3e8c3be216660e5087a7660671b66d6715952ada1d4a647b0c92"
RECORD_FIELD_SURFACE_DIGEST = "d2bc9d4d5df3bc15d30c0febca009de5d2c88dcfa44435a680874108936129f8"


def _digest(lines: list[str]) -> str:
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()


def _record_signatures() -> list[str]:
    signatures: list[str] = []
    for name, value in sorted(vars(records).items()):
        if inspect.isclass(value) and dataclasses.is_dataclass(value):
            signatures.append(f"{name}{inspect.signature(value)}")
    return signatures


def _writer_signatures() -> list[str]:
    return [
        f"{name}{inspect.signature(value)}"
        for name, value in inspect.getmembers(CatalogWriter, inspect.isfunction)
        if not name.startswith("_")
    ]


def test_records_public_constructor_surface_is_stable() -> None:
    signatures = _record_signatures()

    assert len(signatures) == 51
    assert _digest(signatures) == RECORD_SIGNATURE_DIGEST, "\n".join(signatures)


def test_records_public_name_surface_is_stable() -> None:
    names = sorted(records.__all__)

    assert len(names) == 175
    assert all(not name.startswith("_") for name in names)
    assert all(hasattr(records, name) for name in names)
    assert {"REMOTE_OPERATIONS", "REMOTE_OUTCOMES", "REMOTE_RUN_STATUSES"} <= set(names)
    assert _digest(names) == RECORD_PUBLIC_NAMES_DIGEST, "\n".join(names)


def test_record_serialization_and_validator_reflection_paths_are_explicit() -> None:
    record_modules = {
        value.__module__
        for value in vars(records).values()
        if inspect.isclass(value) and dataclasses.is_dataclass(value)
    }

    assert record_modules == {
        "media_catalog.records.acquisition",
        "media_catalog.records.catalog",
        "media_catalog.records.discovery",
        "media_catalog.records.library",
        "media_catalog.records.lookup",
        "media_catalog.records.metadata",
        "media_catalog.records.remote",
        "media_catalog.records.relationships",
        "media_catalog.records.storage",
    }
    assert records.validate_platform.__module__ == "media_catalog.records.common"


def test_record_families_preserve_fields_defaults_and_frozen_behavior() -> None:
    field_lines: list[str] = []

    for name, value in sorted(vars(records).items()):
        if not (inspect.isclass(value) and dataclasses.is_dataclass(value)):
            continue
        assert value.__dataclass_params__.frozen, name
        assert set(value.__slots__) == {f.name for f in dataclasses.fields(value)}, name
        parts: list[str] = []
        for field in dataclasses.fields(value):
            if field.default is not dataclasses.MISSING:
                default = repr(field.default)
            elif field.default_factory is not dataclasses.MISSING:  # type: ignore[misc]
                default = f"factory:{field.default_factory!r}"
            else:
                default = "required"
            parts.append(f"{field.name}={default}")
        field_lines.append(f"{name}({', '.join(parts)})")

    assert len(field_lines) == 51
    assert _digest(field_lines) == RECORD_FIELD_SURFACE_DIGEST, "\n".join(field_lines)


def test_record_annotations_resolve_across_families() -> None:
    for name, value in sorted(vars(records).items()):
        if inspect.isclass(value) and dataclasses.is_dataclass(value):
            hints = typing.get_type_hints(value)
            assert set(hints) == {f.name for f in dataclasses.fields(value)}, name


def test_record_family_validation_smokes() -> None:
    now = "2026-08-16T00:00:00Z"

    valid_families = [
        records.AccountRecord(platform="pixiv", native_id="123", observed_at=now),
        records.CandidateRecord(
            candidate_kind="post",
            relation_kind="repost_of",
            review_state="pending",
            score=1,
            scoring_version="scan-v1",
        ),
        records.RawRecord(
            payload=b"payload",
            media_type="application/json",
            object_kind="post",
            native_id=None,
            observed_at=now,
        ),
        records.RemoteRequestRecord(
            1,
            1,
            "pixiv:fetch_post:99:1",
            "fetch_post",
            "99",
            "success",
            now,
        ),
        records.PostPoolObservationRecord(pool_native_id="1", observed_at=now),
        records.ManagedRootRecord(
            root_kind="source",
            root_identity="dev:ino",
            display_label="source",
        ),
        records.AcquisitionLimits(
            max_items=1,
            max_item_bytes=1,
            max_total_bytes=1,
            max_attempts_per_item=1,
            max_seconds=1,
            max_redirects=1,
            max_quarantine_bytes=0,
        ),
        records.CandidateLookupCheckpointRecord(
            1,
            "continuation",
            "x-v1",
            "{}",
            0,
            0,
            now,
        ),
        records.LibraryExpansionPostRecord(1, 2, now),
    ]

    assert len({type(record).__module__ for record in valid_families}) == 8

    invalid_families = [
        lambda: records.AccountRecord(platform="Pixiv", native_id="123", observed_at=now),
        lambda: records.CandidateRecord(
            candidate_kind="post",
            relation_kind="repost_of",
            review_state="nope",
            score=1,
            scoring_version="scan-v1",
        ),
        lambda: records.RawRecord(
            payload=b"payload",
            media_type="application/json",
            object_kind="post",
            native_id=None,
            observed_at=now,
            transport_key="dapi",
        ),
        lambda: records.RemoteRequestRecord(
            1,
            1,
            "pixiv:fetch_post:99:1",
            "fetch_post",
            "99",
            "exploded",
            now,
        ),
        lambda: records.PostPoolObservationRecord(pool_native_id="", observed_at=now),
        lambda: records.ManagedRootRecord(
            root_kind="bogus",
            root_identity="dev:ino",
            display_label="source",
        ),
        lambda: records.AcquisitionLimits(
            max_items=0,
            max_item_bytes=1,
            max_total_bytes=1,
            max_attempts_per_item=1,
            max_seconds=1,
            max_redirects=1,
            max_quarantine_bytes=0,
        ),
        lambda: records.CandidateLookupCheckpointRecord(
            1, "continuation", "x-v1", "{}", -1, 0, now
        ),
        lambda: records.LibraryExpansionPostRecord(1, 0, now),
    ]

    for construct in invalid_families:
        with pytest.raises(ValueError):
            construct()


def test_catalog_writer_public_method_surface_is_stable() -> None:
    signatures = _writer_signatures()

    assert len(signatures) == 63
    assert _digest(signatures) == WRITER_SIGNATURE_DIGEST, "\n".join(signatures)
    assert CatalogWriter.upsert_managed_root is CatalogWriter.register_managed_root


def test_writer_domains_share_the_caller_transaction(tmp_path: Path) -> None:
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        writer = CatalogWriter(database)

        with pytest.raises(RuntimeError, match="force rollback"), database.transaction():
            writer.upsert_account(
                AccountRecord(
                    platform="pixiv",
                    native_id="123",
                    observed_at="2026-08-16T00:00:00Z",
                )
            )
            writer.register_managed_root(
                ManagedRootRecord(
                    root_kind="source",
                    root_identity="dev:ino",
                    display_label="source",
                )
            )
            raise RuntimeError("force rollback")

        assert database.connection.execute("SELECT COUNT(*) FROM accounts").fetchone()[0] == 0
        assert database.connection.execute("SELECT COUNT(*) FROM managed_roots").fetchone()[0] == 0


def test_writer_upserts_are_idempotent_with_stable_ids(tmp_path: Path) -> None:
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        writer = CatalogWriter(database)
        with database.transaction():
            account = writer.upsert_account(
                AccountRecord("x", "7", "2026-08-16T00:00:00Z", handle="first")
            )
            account_repeat = writer.upsert_account(
                AccountRecord("x", "7", "2026-08-16T00:00:00Z", handle="first")
            )
            account_refreshed = writer.upsert_account(
                AccountRecord("x", "7", "2026-08-17T00:00:00Z", handle="second")
            )
            assert (account.outcome, account_repeat.outcome, account_refreshed.outcome) == (
                "inserted",
                "existing",
                "updated",
            )
            assert account.id == account_repeat.id == account_refreshed.id

            post = writer.upsert_post(PostRecord("x", "42", "2026-08-16T00:00:00Z", text="one"))
            post_repeat = writer.upsert_post(
                PostRecord("x", "42", "2026-08-16T00:00:00Z", text="one")
            )
            post_refreshed = writer.upsert_post(
                PostRecord("x", "42", "2026-08-17T00:00:00Z", text="two")
            )
            assert (post.outcome, post_repeat.outcome, post_refreshed.outcome) == (
                "inserted",
                "existing",
                "updated",
            )
            assert post.id == post_repeat.id == post_refreshed.id

            media = writer.upsert_media(
                post.id,
                MediaOccurrenceRecord("0", 0, "image", observed_at="2026-08-16T00:00:00Z"),
            )
            media_repeat = writer.upsert_media(
                post.id,
                MediaOccurrenceRecord("0", 0, "image", observed_at="2026-08-16T00:00:00Z"),
            )
            assert (media.outcome, media_repeat.outcome) == ("inserted", "existing")
            assert media.id == media_repeat.id

            observation = writer.add_observation(
                post.id, "liked", "fixture", "like:42", "2026-08-16T00:00:00Z"
            )
            observation_repeat = writer.add_observation(
                post.id, "liked", "fixture", "like:42", "2026-08-16T00:00:00Z"
            )
            assert (observation.outcome, observation_repeat.outcome) == ("inserted", "existing")
            assert observation.id == observation_repeat.id

            asset = AssetRecord(
                "a" * 64, "b" * 32, None, 1, "legacy_reference", None, None, "fixture"
            )
            assert writer.link_asset(media.id, asset) == writer.link_asset(media.id, asset)
            assert database.connection.execute("SELECT COUNT(*) FROM assets").fetchone()[0] == 1

            run_id = writer.begin_discovery(
                extractor_version="extract-v1",
                canonicalizer_version="canon-v1",
                recognizer_version="recognize-v1",
                scoring_version="score-v1",
                started_at="2026-08-16T00:00:00Z",
            )
            link_occurrence = LinkOccurrence(
                "post",
                post.id,
                "account.profile",
                "https://example.test/a",
                "2026-08-16T00:00:00Z",
            )
            link_kwargs = {
                "canonical_url": "https://example.test/a",
                "canonicalization_version": "canon-v1",
                "resolution_state": "unresolved",
                "resolution_reason": None,
                "extractor_version": "extract-v1",
                "occurrence_digest": "0" * 64,
                "original_query": "",
                "original_fragment": "",
                "reference": None,
            }
            first_link = writer.store_link_observation(run_id, link_occurrence, **link_kwargs)
            repeat_link = writer.store_link_observation(run_id, link_occurrence, **link_kwargs)
            assert (first_link[0].outcome, repeat_link[0].outcome) == ("inserted", "existing")
            assert first_link[0].id == repeat_link[0].id
            assert first_link[1] is repeat_link[1] is None


def test_writer_error_messages_are_unchanged(tmp_path: Path) -> None:
    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        writer = CatalogWriter(database)

        with pytest.raises(ValueError, match="unknown catalog platform: nosuch"):
            writer.platform_id("nosuch")
        with pytest.raises(ValueError, match="invalid terminal discovery status: paused"):
            writer.finish_discovery(
                1, status="paused", finished_at="2026-08-16T00:00:00Z", counts={}
            )
        with pytest.raises(
            ValueError, match="observation source kind and event key must not be empty"
        ):
            writer.add_observation(1, "liked", "", "", "2026-08-16T00:00:00Z")
        with pytest.raises(
            ValueError, match="raw observation cannot belong to import and remote runs"
        ):
            writer.store_raw(
                RawRecord(b"{}", "application/json", "post", "42", "2026-08-16T00:00:00Z"),
                import_run_id=1,
                remote_run_id=1,
            )
        with pytest.raises(ValueError, match="remote run is missing or already finished"):
            writer.finish_remote_run(
                999999,
                status="complete",
                outcome="success",
                request_count=0,
                page_count=0,
                record_count=0,
                finished_at="2026-08-16T00:00:00Z",
            )
