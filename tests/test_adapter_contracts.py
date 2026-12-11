from __future__ import annotations

import json
from pathlib import Path

import pytest

from media_catalog.adapters import (
    AdapterOperation,
    AdapterOutcome,
    Continuation,
    NormalizedItem,
    NormalizedPage,
    ResponseEnvelope,
    load_fixture_suite,
)
from media_catalog.records import (
    REMOTE_OUTCOMES,
    SOURCE_OPERATIONS,
    RemoteRunRecord,
    validate_remote_outcome,
)

FIXTURES = Path(__file__).parent / "fixtures" / "metadata_adapters"


def test_adapter_contract_values_are_stable_and_continuations_round_trip() -> None:
    assert [operation.value for operation in AdapterOperation] == [
        "fetch_account",
        "fetch_post",
        "list_account_posts",
        "fetch_attribution",
        "fetch_tag",
        "fetch_tag_alias",
        "fetch_pool",
        "fetch_commentary",
        "fetch_notes",
        "search_pools",
        "check_existence",
        "list_related_posts",
    ]
    assert {outcome.value for outcome in AdapterOutcome} >= {
        "success",
        "authentication_required",
        "rate_limited",
        "malformed_response",
        "budget_exhausted",
    }
    continuation = Continuation("pixiv", "v1", {"offset": 2})
    assert Continuation.from_json(continuation.to_json()) == continuation


@pytest.mark.parametrize("operation", ["fetch_tag", "fetch_tag_alias"])
def test_tag_operations_are_valid_remote_run_operations(operation: str) -> None:
    record = RemoteRunRecord(
        platform="e621",
        operation=operation,
        target="fox",
        adapter_version="e621-native-v2",
        schema_version="e621-json-v1",
        request_budget=1,
        page_budget=1,
        record_budget=1,
        time_budget_seconds=1,
        started_at="2026-08-13T00:00:00Z",
    )
    assert record.operation == operation


def _remote_run(platform: str, operation: str) -> RemoteRunRecord:
    return RemoteRunRecord(
        platform=platform,
        operation=operation,
        target="fox",
        adapter_version="adapter-v1",
        schema_version="schema-v1",
        request_budget=1,
        page_budget=1,
        record_budget=1,
        time_budget_seconds=1,
        started_at="2026-08-13T00:00:00Z",
    )


def test_remote_run_operations_are_registered_per_platform(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with pytest.raises(ValueError, match="unregistered remote platform: pypi"):
        _remote_run("pypi", "fetch_tag")
    monkeypatch.setitem(SOURCE_OPERATIONS, "pypi", frozenset({"fetch_package"}))
    assert _remote_run("pypi", "fetch_package").operation == "fetch_package"
    with pytest.raises(ValueError, match="unsupported remote operation for pypi"):
        _remote_run("pypi", "fetch_tag")


def test_source_operation_registry_covers_the_adapter_vocabulary() -> None:
    assert set(SOURCE_OPERATIONS) == {
        "aibooru",
        "danbooru",
        "e621",
        "e926",
        "gelbooru",
        "pawchive",
        "pixiv",
        "rule34",
        "safebooru",
        "sankaku",
        "sharkgone",
        # X runs through the FxTwitter client (bead data-processing-57g):
        # bounded to the two operations its ledger honestly declares.
        "x",
    }
    # X declares a subset (fetch_account, fetch_post); the union still
    # covers the adapter vocabulary.
    assert set().union(*SOURCE_OPERATIONS.values()) == {
        operation.value for operation in AdapterOperation
    }


def test_every_adapter_outcome_is_recordable_in_the_run_ledger() -> None:
    """(live bug, first sankaku artist sweep) metadata adapters raise
    ``response_too_large`` when a provider response exceeds the transport
    byte limit; a run failing that way must still be ledger-recordable,
    or the row is stuck in 'running' and the failure is only a
    ValueError.  The run ledger vocabulary must cover every outcome the
    shared adapter contract can produce."""
    assert {outcome.value for outcome in AdapterOutcome} <= REMOTE_OUTCOMES
    assert validate_remote_outcome("response_too_large") == "response_too_large"


def test_page_record_count_budgets_top_level_entities_not_child_metadata() -> None:
    page = NormalizedPage(
        (
            NormalizedItem("post", "1", {}),
            NormalizedItem("account", "2", {}),
            NormalizedItem("post_tag", "1:tag", {}),
            NormalizedItem("media_occurrence", "1:p0", {}),
            NormalizedItem("external_reference", "1:source", {}),
        )
    )
    assert page.record_count == 2


@pytest.mark.parametrize("object_kind", ["tag", "tag_alias"])
def test_tag_pages_count_as_one_top_level_record(object_kind: str) -> None:
    page = NormalizedPage(
        (
            NormalizedItem(object_kind, "1", {}),
            NormalizedItem("tag_observation", "1:observation", {}),
        )
    )
    assert page.record_count == 1


def test_response_envelope_rejects_secret_bearing_identity_and_headers() -> None:
    common = {
        "provider": "pixiv",
        "instance": "pixiv",
        "operation": AdapterOperation.FETCH_POST,
        "status_code": 200,
        "payload": b"{}",
        "observed_at": "2026-08-10T00:00:00Z",
        "adapter_version": "v1",
        "schema_version": "v1",
    }
    with pytest.raises(ValueError, match="secret-bearing parameter"):
        ResponseEnvelope(request_identity="pixiv:api_key=sentinel", headers={}, **common)
    with pytest.raises(ValueError, match="secret-bearing header"):
        ResponseEnvelope(
            request_identity="pixiv:fetch_post:1",
            headers={"Authorization": "Bearer sentinel"},
            **common,
        )


def test_redacted_fixture_suites_cover_required_contract_cases() -> None:
    pixiv = load_fixture_suite(FIXTURES / "pixiv.json")
    danbooru = load_fixture_suite(FIXTURES / "danbooru.json")
    aibooru = load_fixture_suite(FIXTURES / "aibooru.json")
    oracle = load_fixture_suite(FIXTURES / "gallery_dl_1_32_2.json")

    assert {case.name for case in pixiv.cases} >= {
        "profile",
        "single_page_artwork",
        "multi_page_artwork",
        "ugoira",
        "artwork_listing_page",
        "related_artworks",
        "restricted_artwork",
        "authentication_required",
    }
    assert {case.name for case in danbooru.cases} >= {
        "post_with_attribution",
        "artist_record",
        "post_listing_keyset",
        "deleted_post",
        "rate_limited",
    }
    assert {case.name for case in aibooru.cases} == {
        "compatible_post",
        "incompatible_shape",
    }
    gelbooru = load_fixture_suite(FIXTURES / "gelbooru.json")
    assert {case.name for case in gelbooru.cases} == {
        "post_12370900",
        "post_11605534",
        "variation_distinct_10720246",
        "variation_pair_10791439",
        "variation_pair_10791440",
        "tag_metadata",
        "post_typed_tags_parent_title_synth",
        "post_not_found",
        "authentication_required",
        "authorization_denied",
        "transient_provider",
        "error_envelope",
        "response_oversized",
        "malformed_json",
    }
    assert gelbooru.manifest.provider == "gelbooru"
    safebooru = load_fixture_suite(FIXTURES / "safebooru.json")
    assert {case.name for case in safebooru.cases} == {"post_7272295"}
    assert safebooru.manifest.instance == "safebooru"
    assert safebooru.manifest.schema_version == "safebooru-json-v1"
    sankaku = load_fixture_suite(FIXTURES / "sankaku.json")
    assert {case.name for case in sankaku.cases} == {
        "post_wvaemE6YDaz",
        "keyset_rating_g_first_page",
    }
    assert sankaku.manifest.provider == "sankaku"
    assert sankaku.manifest.schema_version == "sankaku-api-v2-v1"
    e621 = load_fixture_suite(FIXTURES / "e621.json")
    assert {case.name for case in e621.cases} >= {
        "normal_post",
        "deleted_post",
        "null_media_post",
        "video_post",
        "artist_record",
        "tag_record",
        "active_alias",
        "listing_first",
        "listing_continuation",
        "unknown_post",
        "malformed_post",
        "authentication_required",
        "access_denied",
        "rate_limited",
        "transient_provider",
    }
    assert e621.manifest.provider == "e621"
    assert "2e88d6ae29780dbed02e4a5172a1aa0a1b1c91b5" in oracle.manifest.adapter_version


def test_fixtures_are_json_only_and_contain_no_secret_or_media_payload_markers() -> None:
    forbidden = (
        "refresh_token",
        "access_token",
        "api_key",
        '"authorization"',
        "set-cookie",
        "data:image/",
        "base64,",
    )
    for path in sorted(FIXTURES.glob("*.json")):
        raw = path.read_text(encoding="utf-8")
        json.loads(raw)
        lowered = raw.lower()
        assert not any(marker in lowered for marker in forbidden), path
        assert path.stat().st_size < 20_000
