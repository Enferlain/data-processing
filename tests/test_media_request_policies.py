from __future__ import annotations

import json
from pathlib import Path
from types import MappingProxyType

import pytest

from media_catalog.acquisition.policies import (
    AIBOORU_MEDIA_POLICY,
    DANBOORU_MEDIA_POLICY,
    E621_MEDIA_POLICY,
    GELBOORU_MEDIA_POLICY,
    PIXIV_MEDIA_POLICY,
    RULE34_MEDIA_POLICY,
    SAFEBOORU_MEDIA_POLICY,
    X_MEDIA_POLICY,
    CredentialReference,
    MediaRequestPolicy,
    PolicyIdentity,
    RequestPolicyError,
    ResolvedCredentials,
    ResponseExpectations,
    media_request_policy_for_platform,
    safe_failure_diagnostic,
    validate_destination,
    validate_redirect,
)
from media_catalog.database import CatalogDatabase
from media_catalog.persistence.writer import CatalogWriter
from media_catalog.records import (
    AcquisitionAttemptRecord,
    AcquisitionLimits,
    AcquisitionPlanItemRecord,
    AcquisitionPlanRecord,
    AcquisitionRunItemRecord,
    AcquisitionRunRecord,
)

NOW = "2026-08-10T12:00:00Z"


@pytest.mark.parametrize(
    ("url", "category"),
    [
        ("http://i.pximg.net/image.jpg", "scheme_not_allowed"),
        ("https://user:password@i.pximg.net/image.jpg", "userinfo_not_allowed"),
        ("https://127.0.0.1/image.jpg", "ip_literal_not_allowed"),
        ("https://[::1]/image.jpg", "ip_literal_not_allowed"),
        ("https://i.pximg.net:8443/image.jpg", "port_not_allowed"),
        ("https://example.com/image.jpg", "host_not_allowed"),
        ("https://i.pximg.net/image.jpg#secret", "fragment_not_allowed"),
    ],
)
def test_destination_validation_fails_closed_without_reflecting_url(
    url: str, category: str
) -> None:
    marker = "password" if "password" in url else "image.jpg"
    with pytest.raises(RequestPolicyError) as captured:
        validate_destination(url, allowed_hosts=frozenset({"i.pximg.net"}))

    assert captured.value.category == category
    assert marker not in str(captured.value)
    assert url not in repr(captured.value)


def test_redirect_validation_checks_every_resolved_destination() -> None:
    current = "https://i.pximg.net/img-original/signed.jpg?token=top-secret"
    assert validate_redirect(
        current,
        "/img-original/next.jpg?signature=hidden",
        allowed_hosts=frozenset({"i.pximg.net"}),
    ).startswith("https://i.pximg.net/")

    for location in (
        "http://i.pximg.net/downgrade.jpg",
        "https://example.com/off-policy.jpg",
        "//127.0.0.1/private.jpg",
        "https://person:secret@i.pximg.net/private.jpg",
    ):
        with pytest.raises(RequestPolicyError) as captured:
            validate_redirect(current, location, allowed_hosts=frozenset({"i.pximg.net"}))
        rendered = f"{captured.value!r} {captured.value}"
        assert "top-secret" not in rendered
        assert "secret" not in rendered


def test_pixiv_original_and_ugoira_recipes_are_ephemeral_and_redacted() -> None:
    original_url = "https://i.pximg.net/img-original/work.jpg?token=signed-value"
    original = PIXIV_MEDIA_POLICY.recipe(
        media_occurrence_id=17,
        variant_key="original",
        selected_url=original_url,
    )
    archive = PIXIV_MEDIA_POLICY.recipe(
        media_occurrence_id=18,
        variant_key="archive",
        selected_url="https://i.pximg.net/img-zip-ugoira/work.zip?expires=123",
    )

    assert original.url == original_url
    assert original.headers == {"Referer": "https://app-api.pixiv.net/"}
    assert original.operation == "download-image"
    assert archive.operation == "download-ugoira-archive"
    assert archive.response.accepts("application/zip")
    assert original.response.accepts("image/jpeg; charset=binary")
    assert original.credential_reference is None
    assert len(original.request_identity) == 64
    public = json.dumps(original.as_dict(), sort_keys=True)
    assert original_url not in public
    assert "signed-value" not in public
    assert "signed-value" not in repr(original)


@pytest.mark.parametrize(
    ("policy", "url"),
    [
        (DANBOORU_MEDIA_POLICY, "https://cdn.donmai.us/original/file.jpg"),
        (DANBOORU_MEDIA_POLICY, "https://danbooru.donmai.us/data/sample.jpg"),
        (AIBOORU_MEDIA_POLICY, "https://aibooru.download/data/file.png"),
        (AIBOORU_MEDIA_POLICY, "https://safe.aibooru.online/data/preview.jpg"),
        (AIBOORU_MEDIA_POLICY, "https://general.aibooru.online/data/sample.jpg"),
    ],
)
@pytest.mark.parametrize("variant", ["original", "sample", "preview"])
def test_danbooru_family_recipes_cover_explicit_instances_and_variants(
    policy: MediaRequestPolicy, url: str, variant: str
) -> None:
    recipe = policy.recipe(
        media_occurrence_id=71,
        variant_key=variant,
        selected_url=url,
    )

    assert recipe.operation == f"download-{variant}"
    assert recipe.headers["Referer"].startswith("https://")
    assert recipe.response.accepts("image/webp")
    assert recipe.credential_reference is None


def test_danbooru_policy_rejects_unknown_variant_and_cross_instance_host() -> None:
    with pytest.raises(RequestPolicyError, match="variant"):
        DANBOORU_MEDIA_POLICY.recipe(
            media_occurrence_id=1,
            variant_key="thumbnail-unknown",
            selected_url="https://cdn.donmai.us/a.jpg",
        )
    with pytest.raises(RequestPolicyError) as captured:
        DANBOORU_MEDIA_POLICY.recipe(
            media_occurrence_id=1,
            variant_key="original",
            selected_url="https://aibooru.download/a.jpg",
        )
    assert captured.value.category == "host_not_allowed"


@pytest.mark.parametrize(
    "url",
    [
        "https://static1.e621.net/original/ab/file.jpg",
        "https://static2.e621.net/sample/ab/file.jpg?token=returned",
        "https://static9.e621.net/preview/file.jpg",
        "https://static1.e621.net:443/original/file.webm",
    ],
)
@pytest.mark.parametrize("variant", ["original", "sample", "preview"])
def test_e621_policy_accepts_returned_static_media_urls(url: str, variant: str) -> None:
    recipe = E621_MEDIA_POLICY.recipe(
        media_occurrence_id=72,
        variant_key=variant,
        selected_url=url,
    )

    assert recipe.provider == "e621"
    assert recipe.policy.version == "e621-media-v1"
    assert recipe.operation == f"download-{variant}"
    assert recipe.headers == {
        "User-Agent": "data-processing-tools/0.1 (metadata-only e621 catalog)",
        "Referer": "https://e621.net/",
    }
    assert recipe.response.accepts("image/jpeg; charset=binary")
    assert recipe.response.accepts("video/webm")
    assert not recipe.response.accepts("text/html")
    assert not recipe.response.accepts(None)


@pytest.mark.parametrize(
    ("url", "category"),
    [
        ("https://e621.net/data/file.jpg", "host_not_allowed"),
        ("https://staticevil.e621.net/data/file.jpg", "host_not_allowed"),
        ("https://static10.e621.net/data/file.jpg", "host_not_allowed"),
        ("https://static0.e621.net/data/file.jpg", "host_not_allowed"),
        ("https://static1.evil.example/data/file.jpg", "host_not_allowed"),
        ("http://static1.e621.net/data/file.jpg", "scheme_not_allowed"),
        ("https://static1.e621.net:8443/data/file.jpg", "port_not_allowed"),
        ("https://user:secret@static1.e621.net/data/file.jpg", "userinfo_not_allowed"),
    ],
)
def test_e621_policy_rejects_untrusted_media_destinations(url: str, category: str) -> None:
    with pytest.raises(RequestPolicyError) as captured:
        E621_MEDIA_POLICY.recipe(
            media_occurrence_id=72,
            variant_key="original",
            selected_url=url,
        )

    assert captured.value.category == category
    assert "secret" not in str(captured.value)
    assert url not in repr(captured.value)


@pytest.mark.parametrize(
    "url",
    [
        "https://pbs.twimg.com/media/HKDHWLbbwAEmnEf.jpg?format=jpg&name=orig",
        "https://pbs.twimg.com/media/HNf3cvuaMAA045R.png?format=png&name=small",
    ],
)
@pytest.mark.parametrize("variant", ["primary", "original"])
def test_x_policy_accepts_pbs_photo_urls(url: str, variant: str) -> None:
    recipe = X_MEDIA_POLICY.recipe(
        media_occurrence_id=120,
        variant_key=variant,
        selected_url=url,
    )

    assert recipe.provider == "x"
    assert recipe.policy.version == "x-media-v1"
    assert recipe.operation == "download-photo"
    # The public pbs CDN needs no Referer; the policy sends only a UA.
    assert set(recipe.headers) == {"User-Agent"}
    assert recipe.response.accepts("image/jpeg")
    assert not recipe.response.accepts("video/mp4")
    assert not recipe.response.accepts("text/html")
    assert not recipe.response.accepts(None)


@pytest.mark.parametrize(
    ("url", "category"),
    [
        ("https://video.twimg.com/tweet_video/file.mp4", "host_not_allowed"),
        ("https://ton.twimg.com/1.1/ton/base/file.jpg", "host_not_allowed"),
        ("https://pbs.evil.example/media/file.jpg", "host_not_allowed"),
        ("http://pbs.twimg.com/media/file.jpg", "scheme_not_allowed"),
        ("https://pbs.twimg.com:8443/media/file.jpg", "port_not_allowed"),
        ("https://user:secret@pbs.twimg.com/media/file.jpg", "userinfo_not_allowed"),
    ],
)
def test_x_policy_rejects_untrusted_media_destinations(url: str, category: str) -> None:
    with pytest.raises(RequestPolicyError) as captured:
        X_MEDIA_POLICY.recipe(
            media_occurrence_id=120,
            variant_key="primary",
            selected_url=url,
        )

    assert captured.value.category == category
    assert "secret" not in str(captured.value)
    assert url not in repr(captured.value)


def test_x_policy_rejects_unknown_variant() -> None:
    with pytest.raises(RequestPolicyError, match="variant"):
        X_MEDIA_POLICY.recipe(
            media_occurrence_id=120,
            variant_key="archive",
            selected_url="https://pbs.twimg.com/media/file.jpg?format=jpg&name=orig",
        )


def test_x_policy_is_registered_for_the_x_platform() -> None:
    assert media_request_policy_for_platform("x") is X_MEDIA_POLICY


@pytest.mark.parametrize(
    "url",
    [
        "https://s.sankakucomplex.com/data/47/d0/47d09b44546fe485bc5aec36788af1db.png?e=1797454151&m=token",
        "https://v.sankakucomplex.com/data/97/8d/978dc27781b83f2346c220757f142a77.jpg?e=1797454151&m=token",
    ],
)
def test_sankaku_policy_accepts_both_observed_cdn_hosts(url: str) -> None:
    """(2026-12-16) The live API's file_url returns BOTH hosts: s. for the
    broad post population (200/200 sampled sweep payloads), v. for some
    posts. Both are admitted — both are observed on the wire."""
    policy = media_request_policy_for_platform("sankaku")
    recipe = policy.recipe(
        media_occurrence_id=3494,
        variant_key="primary",
        selected_url=url,
    )

    assert recipe.provider == "sankaku"
    assert recipe.policy.version == "sankaku-media-v2"
    assert recipe.response.accepts("image/png")
    assert recipe.response.accepts("video/mp4")


@pytest.mark.parametrize(
    ("url", "category"),
    [
        ("https://cdn.sankakucomplex.com/data/file.jpg", "host_not_allowed"),
        ("https://sankakucomplex.com/data/file.jpg", "host_not_allowed"),
        ("https://s.evil.example/data/file.jpg", "host_not_allowed"),
        ("http://s.sankakucomplex.com/data/file.jpg", "scheme_not_allowed"),
        ("https://s.sankakucomplex.com:8443/data/file.jpg", "port_not_allowed"),
    ],
)
def test_sankaku_policy_rejects_untrusted_media_destinations(url: str, category: str) -> None:
    policy = media_request_policy_for_platform("sankaku")
    with pytest.raises(RequestPolicyError) as captured:
        policy.recipe(
            media_occurrence_id=3494,
            variant_key="primary",
            selected_url=url,
        )

    assert captured.value.category == category


def test_e621_policy_validates_each_redirect_without_deriving_urls() -> None:
    selected = "https://static1.e621.net/original/ab/returned.jpg?signature=hidden"
    recipe = E621_MEDIA_POLICY.recipe(
        media_occurrence_id=73,
        variant_key="original",
        selected_url=selected,
    )
    assert E621_MEDIA_POLICY.validate_redirect(recipe.url, "/sample/ab/next.jpg").startswith(
        "https://static1.e621.net/"
    )

    for location in (
        "https://static10.e621.net/data/next.jpg",
        "https://staticevil.e621.net/data/next.jpg",
        "https://example.com/data/next.jpg",
        "http://static1.e621.net/data/next.jpg",
    ):
        with pytest.raises(RequestPolicyError) as captured:
            E621_MEDIA_POLICY.validate_redirect(recipe.url, location)
        assert captured.value.category in {"host_not_allowed", "scheme_not_allowed"}
        assert "hidden" not in repr(captured.value)


def test_e621_policy_uses_only_returned_url_and_redacts_identity() -> None:
    selected = "https://static1.e621.net/original/ab/declared-md5.jpg?token=secret"
    recipe = E621_MEDIA_POLICY.recipe(
        media_occurrence_id=74,
        variant_key="original",
        selected_url=selected,
    )

    assert recipe.url == selected
    assert len(recipe.request_identity) == 64
    public = json.dumps(recipe.as_dict(), sort_keys=True) + repr(recipe)
    assert selected not in public
    assert "secret" not in public
    with pytest.raises(RequestPolicyError, match="HTTPS"):
        E621_MEDIA_POLICY.recipe(
            media_occurrence_id=74,
            variant_key="original",
            selected_url=None,  # type: ignore[arg-type]
        )


def test_e621_policy_registration_and_variant_boundary() -> None:
    assert media_request_policy_for_platform("e621") is E621_MEDIA_POLICY
    with pytest.raises(RequestPolicyError, match="variant"):
        E621_MEDIA_POLICY.recipe(
            media_occurrence_id=75,
            variant_key="primary",
            selected_url="https://static1.e621.net/original/ab/file.jpg",
        )


def test_policy_lookup_and_retry_classification() -> None:
    assert media_request_policy_for_platform("pixiv") is PIXIV_MEDIA_POLICY
    assert media_request_policy_for_platform("danbooru") is DANBOORU_MEDIA_POLICY
    assert media_request_policy_for_platform("aibooru") is AIBOORU_MEDIA_POLICY
    assert media_request_policy_for_platform("unknown") is None

    expected = {
        401: ("authentication_required", False),
        403: ("authorization_denied", False),
        404: ("unavailable", False),
        410: ("unavailable", False),
        429: ("rate_limited", True),
        500: ("transient_provider", True),
        503: ("transient_provider", True),
        418: ("invalid_content", False),
        200: ("success", False),
    }
    for status, result in expected.items():
        classification = PIXIV_MEDIA_POLICY.classify_status(status)
        assert (classification.category, classification.retryable) == result


def test_credentials_and_request_diagnostics_never_render_values() -> None:
    bearer = "Bearer super-secret-token"
    cookie = "session=super-secret-cookie"
    credentials = ResolvedCredentials(
        headers={"Authorization": bearer},
        cookies={"Cookie": cookie},
    )
    assert bearer not in repr(credentials)
    assert cookie not in repr(credentials)

    class AuthenticatedFixturePolicy(MediaRequestPolicy):
        identity = PolicyIdentity("fixture-media", "fixture-media-v1")
        provider = "fixture"
        allowed_hosts = frozenset({"media.fixture.invalid"})
        redirect_hosts = allowed_hosts
        headers = MappingProxyType({"Accept": "image/*"})
        response_expectations = ResponseExpectations(("image/",))
        credential_reference = CredentialReference("fixture-media-credentials")

    signed_url = (
        "https://media.fixture.invalid/a.jpg?"
        "X-Amz-Credential=secret-config&X-Amz-Signature=signed-secret"
    )
    recipe = AuthenticatedFixturePolicy().recipe(
        media_occurrence_id=99,
        variant_key="original",
        selected_url=signed_url,
    )
    output = json.dumps(recipe.as_dict(), sort_keys=True) + repr(recipe)
    assert signed_url not in output
    assert "secret-config" not in output
    assert "signed-secret" not in output
    assert bearer not in output
    assert cookie not in output
    assert "fixture-media-credentials" in output

    failure = RuntimeError(f"request {signed_url} failed with {bearer} and Cookie: {cookie}")
    diagnostic = safe_failure_diagnostic("fixture", "policy_failure", error=failure)
    assert diagnostic == "fixture:policy_failure"
    assert signed_url not in diagnostic
    assert bearer not in diagnostic
    assert cookie not in diagnostic


def test_provider_exact_claims_apply_only_to_original_representation() -> None:
    for policy in (PIXIV_MEDIA_POLICY, DANBOORU_MEDIA_POLICY, AIBOORU_MEDIA_POLICY):
        assert policy.declared_exact_claims_apply("primary")
        assert policy.declared_exact_claims_apply("original")
        assert not policy.declared_exact_claims_apply("sample")
        assert not policy.declared_exact_claims_apply("preview")
    assert not E621_MEDIA_POLICY.declared_exact_claims_apply("primary")
    assert E621_MEDIA_POLICY.declared_exact_claims_apply("original")
    assert not E621_MEDIA_POLICY.declared_exact_claims_apply("sample")
    assert not E621_MEDIA_POLICY.declared_exact_claims_apply("preview")


def test_explicit_443_is_allowed_but_redirect_hosts_remain_exact() -> None:
    recipe = PIXIV_MEDIA_POLICY.recipe(
        media_occurrence_id=1,
        variant_key="original",
        selected_url="https://i.pximg.net:443/image.jpg",
    )
    assert recipe.provider == "pixiv"
    with pytest.raises(RequestPolicyError, match="trusted"):
        PIXIV_MEDIA_POLICY.validate_redirect(recipe.url, "https://sub.i.pximg.net/image.jpg")


def test_persisted_attempt_contains_only_redacted_request_evidence(tmp_path: Path) -> None:
    signed_url = "https://i.pximg.net/a.jpg?token=persisted-secret"
    bearer = "Bearer persisted-bearer"
    recipe = PIXIV_MEDIA_POLICY.recipe(
        media_occurrence_id=1,
        variant_key="original",
        selected_url=signed_url,
    )
    diagnostic = safe_failure_diagnostic(
        "pixiv",
        "policy_failure",
        error=RuntimeError(f"{signed_url} Authorization: {bearer}"),
    )

    with CatalogDatabase(tmp_path / "catalog.sqlite3") as database:
        writer = CatalogWriter(database)
        with database.transaction():
            platform_id = int(
                database.connection.execute(
                    "SELECT platform_id FROM platforms WHERE platform_key = 'pixiv'"
                ).fetchone()[0]
            )
            post_id = int(
                database.connection.execute(
                    """INSERT INTO posts (
                           platform_id, native_post_id, first_seen_at, last_seen_at
                       ) VALUES (?, 'fixture-post', ?, ?)""",
                    (platform_id, NOW, NOW),
                ).lastrowid
            )
            occurrence_id = int(
                database.connection.execute(
                    """INSERT INTO media_occurrences (
                           post_id, source_key, media_index, media_type, remote_url,
                           observed_at
                       ) VALUES (?, 'fixture:p0', 0, 'image', ?, ?)""",
                    (post_id, signed_url, NOW),
                ).lastrowid
            )
            database.connection.execute(
                """INSERT INTO managed_roots (
                       managed_root_id, root_kind, root_identity, display_label, created_at
                   ) VALUES (1, 'managed', 'fixture-dev:fixture-ino', 'managed', ?)""",
                (NOW,),
            )
            plan_id = writer.create_acquisition_plan(
                AcquisitionPlanRecord("plan-v1", "a" * 64, 1, 1, 0, 0, NOW)
            )
            plan_item_id = writer.add_acquisition_plan_item(
                AcquisitionPlanItemRecord(
                    plan_id,
                    "fixture-item",
                    occurrence_id,
                    "original",
                    "b" * 64,
                    recipe.policy.key,
                    recipe.policy.version,
                    "eligible",
                    NOW,
                )
            )
            run_id = writer.begin_acquisition_run(
                AcquisitionRunRecord(
                    plan_id,
                    1,
                    AcquisitionLimits(1, 1000, 1000, 1, 30, 1, 1000),
                    1,
                    NOW,
                )
            )
            run_item_id = writer.record_acquisition_run_item(
                AcquisitionRunItemRecord(run_id, plan_item_id, "running", NOW, NOW)
            )
            writer.record_acquisition_attempt(
                AcquisitionAttemptRecord(
                    run_item_id,
                    1,
                    "failed",
                    recipe.request_identity,
                    recipe.policy.key,
                    recipe.policy.version,
                    NOW,
                    outcome="policy_failure",
                    diagnostic=diagnostic,
                    finished_at=NOW,
                )
            )

        attempt = database.connection.execute("SELECT * FROM media_acquisition_attempts").fetchone()
        durable = json.dumps(dict(attempt), sort_keys=True)
        assert recipe.request_identity in durable
        assert "pixiv:policy_failure" in durable
        assert signed_url not in durable
        assert "persisted-secret" not in durable
        assert bearer not in durable


@pytest.mark.parametrize(
    ("policy", "url", "referer"),
    [
        # Live-captured 2026-11-05 (bead data-processing-3xv): gelbooru's CDN
        # 302s to an HTML page without the https://gelbooru.com/ Referer.
        (
            GELBOORU_MEDIA_POLICY,
            "https://img4.gelbooru.com/images/76/1b/a.jpg",
            "https://gelbooru.com/",
        ),
        (
            RULE34_MEDIA_POLICY,
            "https://api-cdn.rule34.xxx/images/2495/b.png",
            "https://rule34.xxx/",
        ),
        (
            SAFEBOORU_MEDIA_POLICY,
            "https://safebooru.org/images/4439/c.png",
            "https://safebooru.org/",
        ),
    ],
)
def test_gelbooru_family_policies_cover_captured_hosts(
    policy: MediaRequestPolicy, url: str, referer: str
) -> None:
    recipe = policy.recipe(media_occurrence_id=9, variant_key="original", selected_url=url)
    assert recipe.operation == "download-original"
    assert recipe.headers["Referer"] == referer
    assert recipe.credential_reference is None


def test_gelbooru_policy_rejects_uncaptured_hosts() -> None:
    # img1..img3 are plausible gelbooru CDN hosts but were never observed on
    # the wire; the policy pins only what a live capture showed.
    with pytest.raises(RequestPolicyError, match="host is not trusted"):
        GELBOORU_MEDIA_POLICY.recipe(
            media_occurrence_id=1,
            variant_key="original",
            selected_url="https://img3.gelbooru.com/images/76/1b/a.jpg",
        )


def test_danbooru_family_sends_identifying_user_agent() -> None:
    """Danbooru's CDN enforces the site bot policy: browser and library
    default User-Agents get 403 and only a descriptive custom agent with the
    site Referer is served (live matrix 2026-11-08: default-ua 403, browser
    403, custom 'data-processing-tools/0.1' agent 200)."""
    cases = (
        (DANBOORU_MEDIA_POLICY, "https://cdn.donmai.us/a.jpg", "https://danbooru.donmai.us/"),
        (AIBOORU_MEDIA_POLICY, "https://cdn.aibooru.download/a.jpg", "https://aibooru.online/"),
        (GELBOORU_MEDIA_POLICY, "https://img4.gelbooru.com/a.jpg", "https://gelbooru.com/"),
    )
    for policy, url, referer in cases:
        recipe = policy.recipe(media_occurrence_id=1, variant_key="original", selected_url=url)
        assert recipe.headers["User-Agent"] == "data-processing-tools/0.1 (metadata-only catalog)"
        assert recipe.headers["Referer"] == referer
