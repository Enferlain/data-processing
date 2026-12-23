from __future__ import annotations

from pathlib import Path
from typing import Any

from media_catalog.database import CatalogDatabase
from media_catalog.persistence.reads import read_connection as _connection
from media_catalog.persistence.reads import rows as _rows_on


def _rows(database: CatalogDatabase | Path | str, sql: str, values: tuple = ()) -> list[dict]:
    with _connection(database) as connection:
        return _rows_on(connection, sql, values)


def list_remote_runs(
    database: CatalogDatabase | Path | str,
    *,
    limit: int = 100,
) -> list[dict[str, Any]]:
    if limit <= 0:
        raise ValueError("limit must be positive")
    return _rows(
        database,
        """SELECT rr.remote_run_id, p.platform_key AS platform, rr.instance_host,
                  rr.operation, rr.target, rr.adapter_version, rr.schema_version,
                  rr.transport_key, rr.transport_version,
                  rr.resumed_from_run_id, rr.status, rr.request_budget, rr.page_budget,
                  rr.record_budget, rr.time_budget_seconds, rr.request_count, rr.page_count,
                  rr.record_count, rr.termination_outcome, rr.budget_boundary, rr.retry_after,
                  rr.diagnostic_summary, rr.started_at, rr.finished_at
           FROM remote_runs rr JOIN platforms p USING(platform_id)
           ORDER BY rr.remote_run_id DESC LIMIT ?""",
        (limit,),
    )


def get_remote_run(
    database: CatalogDatabase | Path | str,
    remote_run_id: int,
) -> dict[str, Any] | None:
    with _connection(database) as connection:
        runs = _rows_on(
            connection,
            """SELECT rr.remote_run_id, p.platform_key AS platform, rr.instance_host,
                  rr.operation, rr.target, rr.adapter_version, rr.schema_version,
                  rr.transport_key, rr.transport_version,
                  rr.resumed_from_run_id, rr.status, rr.request_count, rr.page_count,
                  rr.record_count, rr.termination_outcome, rr.budget_boundary, rr.retry_after,
                  rr.diagnostic_summary, rr.started_at, rr.finished_at
           FROM remote_runs rr JOIN platforms p USING(platform_id)
           WHERE rr.remote_run_id = ?""",
            (remote_run_id,),
        )
        if not runs:
            return None
        runs[0]["requests"] = _rows_on(
            connection,
            """SELECT remote_request_id, attempt_number, request_identity, operation, target,
                  status_code, outcome, retry_after, rate_limit_state,
                  response_adapter_version, response_schema_version, object_kind, native_id,
                  media_type, response_size, request_started_at, response_observed_at,
                  request_finished_at, transport_key, transport_version
           FROM remote_requests WHERE remote_run_id = ? ORDER BY attempt_number""",
            (remote_run_id,),
        )
        runs[0]["checkpoints"] = _rows_on(
            connection,
            """SELECT remote_checkpoint_id, operation, target, continuation_adapter,
                  continuation_version, last_page_identity, page_count, committed_at,
                  transport_key, transport_version
           FROM remote_checkpoints WHERE remote_run_id = ?
           ORDER BY remote_checkpoint_id""",
            (remote_run_id,),
        )
        return runs[0]


def list_post_tags(
    database: CatalogDatabase | Path | str,
    post_id: int,
) -> list[dict[str, Any]]:
    return _rows(
        database,
        """SELECT t.tag_id, p.platform_key AS platform, t.category, t.name,
                  t.normalization_version, t.provider_tag_id, t.native_category,
                  t.native_category_code, t.post_count, t.is_locked,
                  pt.first_seen_at, pt.last_seen_at,
                  COUNT(pto.post_tag_observation_id) AS observation_count
           FROM post_tags pt JOIN tags t USING(tag_id) JOIN platforms p USING(platform_id)
           LEFT JOIN post_tag_observations pto USING(post_tag_id)
           WHERE pt.post_id = ? GROUP BY pt.post_tag_id ORDER BY t.category, t.name""",
        (post_id,),
    )


def list_post_external_references(
    database: CatalogDatabase | Path | str,
    post_id: int,
) -> list[dict[str, Any]]:
    return _rows(
        database,
        """SELECT per.post_external_reference_id, per.reference_kind,
                  el.canonical_url AS observed_url, p.platform_key AS target_platform,
                  pr.object_kind AS target_object_kind,
                  pr.identifier_kind AS target_identifier_kind,
                  pr.native_identifier AS target_native_identifier, per.observed_at
           FROM post_external_references per
           LEFT JOIN external_links el USING(external_link_id)
           LEFT JOIN platform_references pr USING(platform_reference_id)
           LEFT JOIN platforms p ON p.platform_id = pr.platform_id
           WHERE per.post_id = ? ORDER BY per.post_external_reference_id""",
        (post_id,),
    )


def list_account_external_links(
    database: CatalogDatabase | Path | str,
    account_id: int,
) -> list[dict[str, Any]]:
    return _rows(
        database,
        """SELECT ael.account_external_link_id, el.canonical_url, ael.source_context,
                  ael.observed_at
           FROM account_external_links ael JOIN external_links el USING(external_link_id)
           WHERE ael.account_id = ? ORDER BY ael.account_external_link_id""",
        (account_id,),
    )


def list_attributions(
    database: CatalogDatabase | Path | str,
    *,
    platform: str | None = None,
) -> list[dict[str, Any]]:
    where = "WHERE p.platform_key = ?" if platform is not None else ""
    values = (platform,) if platform is not None else ()
    return _rows(
        database,
        f"""SELECT ae.attribution_entity_id, p.platform_key AS platform, ae.instance_host,
                   ae.provider_attribution_id, ae.adapter_version, ae.availability,
                   ae.first_seen_at, ae.last_seen_at,
                   COUNT(DISTINCT an.attribution_name_id) AS name_count,
                   COUNT(DISTINCT au.attribution_url_id) AS url_count
            FROM attribution_entities ae JOIN platforms p USING(platform_id)
            LEFT JOIN attribution_names an USING(attribution_entity_id)
            LEFT JOIN attribution_urls au USING(attribution_entity_id)
            {where} GROUP BY ae.attribution_entity_id
            ORDER BY ae.attribution_entity_id""",
        values,
    )


def list_tag_alias_observations(
    database: CatalogDatabase | Path | str,
    *,
    platform: str | None = None,
    antecedent: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    if limit <= 0:
        raise ValueError("limit must be positive")
    clauses = []
    values: list[object] = []
    if platform is not None:
        clauses.append("p.platform_key = ?")
        values.append(platform)
    if antecedent is not None:
        clauses.append("ta.antecedent_name = ?")
        values.append(antecedent)
    where = "WHERE " + " AND ".join(clauses) if clauses else ""
    values.append(limit)
    return _rows(
        database,
        f"""SELECT ta.tag_alias_observation_id, p.platform_key AS platform,
                   ta.provider_alias_id, ta.antecedent_name, ta.consequent_name,
                   ta.status, ta.post_count, ta.creator_id, ta.created_at,
                   ta.updated_at, ta.reason, ta.forum_topic_id, ta.observed_at
            FROM tag_alias_observations ta JOIN platforms p USING(platform_id)
            {where} ORDER BY ta.observed_at DESC, ta.tag_alias_observation_id DESC LIMIT ?""",
        tuple(values),
    )


def list_post_metadata_observations(
    database: CatalogDatabase | Path | str,
    post_id: int,
) -> list[dict[str, Any]]:
    return _rows(
        database,
        """SELECT post_metadata_observation_id, post_id, observed_at,
                  score_up, score_down, score_total, favorite_count, comment_count,
                  flag_deleted, flag_pending, flag_flagged
           FROM post_metadata_observations
           WHERE post_id = ? ORDER BY observed_at, post_metadata_observation_id""",
        (post_id,),
    )


def list_post_pool_observations(
    database: CatalogDatabase | Path | str,
    post_id: int,
) -> list[dict[str, Any]]:
    return _rows(
        database,
        """SELECT post_pool_observation_id, post_id, pool_native_id, observed_at
           FROM post_pool_observations
           WHERE post_id = ? ORDER BY observed_at, post_pool_observation_id""",
        (post_id,),
    )


def list_post_flag_observations(
    database: CatalogDatabase | Path | str,
    post_id: int,
) -> list[dict[str, Any]]:
    return _rows(
        database,
        """SELECT post_flag_observation_id, post_id, flag_name, flag_value, observed_at
           FROM post_flag_observations
           WHERE post_id = ? ORDER BY observed_at, post_flag_observation_id""",
        (post_id,),
    )


class RemoteQueryService:
    def __init__(self, database: CatalogDatabase | Path | str) -> None:
        self.database = database

    def runs(self, *, limit: int = 100) -> list[dict[str, Any]]:
        return list_remote_runs(self.database, limit=limit)

    def run(self, remote_run_id: int) -> dict[str, Any] | None:
        return get_remote_run(self.database, remote_run_id)

    def post_tags(self, post_id: int) -> list[dict[str, Any]]:
        return list_post_tags(self.database, post_id)

    def post_external_references(self, post_id: int) -> list[dict[str, Any]]:
        return list_post_external_references(self.database, post_id)

    def account_external_links(self, account_id: int) -> list[dict[str, Any]]:
        return list_account_external_links(self.database, account_id)

    def attributions(self, *, platform: str | None = None) -> list[dict[str, Any]]:
        return list_attributions(self.database, platform=platform)

    def tag_aliases(
        self,
        *,
        platform: str | None = None,
        antecedent: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        return list_tag_alias_observations(
            self.database, platform=platform, antecedent=antecedent, limit=limit
        )

    def post_metadata(self, post_id: int) -> list[dict[str, Any]]:
        return list_post_metadata_observations(self.database, post_id)

    def post_pools(self, post_id: int) -> list[dict[str, Any]]:
        return list_post_pool_observations(self.database, post_id)

    def post_flags(self, post_id: int) -> list[dict[str, Any]]:
        return list_post_flag_observations(self.database, post_id)


MAX_RAW_LIST_LIMIT = 200
DEFAULT_RAW_MAX_BYTES = 32_768
MAX_RAW_MAX_BYTES = 512 * 1024

_EXTRA_SECRET_KEYS = frozenset(
    {
        "x_api_key",
        "x_auth_token",
        "auth_token",
        "client_secret",
        "secret",
        "session",
        "session_id",
        "sessionid",
        "csrf_token",
        "x_csrf_token",
        "bearer",
        "proxy_authorization",
        "private_key",
        "passwd",
        "pwd",
        "oauth_token",
        "id_token",
        "ct0",
        "set_cookie",
    }
)


def _normalize_key(key: str) -> str:
    return key.strip().lower().replace("-", "_")


def _trim_utf8(data: bytes, max_bytes: int) -> str:
    if len(data) <= max_bytes:
        return data.decode("utf-8", errors="replace")
    clipped = data[:max_bytes]
    # Walk back off any truncated trailing UTF-8 continuation sequence.
    while clipped:
        try:
            return clipped.decode("utf-8")
        except UnicodeDecodeError as error:
            if error.reason == "unexpected end of data" and error.start > 0:
                clipped = clipped[: error.start]
            else:
                return clipped.decode("utf-8", errors="replace")
    return ""


def _redact_url_query(value: str, *, _secrets: frozenset[str]) -> str:
    """Strip userinfo, secret-named query parameters, and fragments from a URL."""
    from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

    from media_catalog.adapters.gelbooru.redaction import REDACTED, sanitize_url

    try:
        cleaned = sanitize_url(value)
        if cleaned == REDACTED:
            return REDACTED
        parts = urlsplit(cleaned)
        if not parts.query and not parts.fragment:
            return cleaned
        # Handle both '&' and ';' query separators conservatively.
        normalized_query = parts.query.replace(";", "&")
        pairs = [
            (
                key,
                REDACTED
                if _normalize_key(key) in _secrets
                else _redact_text_secrets(item, _secrets=_secrets),
            )
            for key, item in parse_qsl(normalized_query, keep_blank_values=True)
        ]
        return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(pairs), ""))
    except ValueError:
        return REDACTED


def _redact_text_secrets(value: str, *, _secrets: frozenset[str]) -> str:
    """Redact embedded URLs, bearer tokens, auth headers, and local paths in text."""
    import re

    from media_catalog.adapters.gelbooru.redaction import REDACTED

    # Redact embedded URLs (http/https/ftp/ws/wss/postgres).
    text = re.sub(
        r"""(?i)\b(?:https?|ftp|wss?|postgres(?:ql)?)://[^\s"'<>)]+""",
        lambda m: _redact_url_query(m.group(0), _secrets=_secrets),
        value,
    )
    # Redact Bearer tokens and explicit Authorization/Cookie header values.
    text = re.sub(r"(?i)\b(bearer)\s+[A-Za-z0-9._~+/=-]+", r"\1 " + REDACTED, text)
    text = re.sub(
        r"(?i)\b(authorization|proxy-authorization|cookie|set-cookie)(\s*[:=]\s*)[^\r\n,;\"']+",
        rf"\1\2{REDACTED}",
        text,
    )
    # Redact key=value / key:value secret assignments in HTML/XML/plain text.
    text = re.sub(
        r"(?i)\b(api[_-]?key|access[_-]?token|refresh[_-]?token|auth[_-]?token|"
        r"csrf[_-]?token|client[_-]?secret|session[_-]?id|password|passwd|token)"
        r"(\s*[:=]\s*['\"]?)[^'\"\s&;>]+",
        rf"\1\2{REDACTED}",
        text,
    )
    # Redact file:// URIs and Windows drive-letter paths.
    text = re.sub(r"(?i)\bfile:///[^\s\"'<>]+", "<redacted-path>", text)
    text = re.sub(r"\b[A-Za-z]:\\[^\s\"'<>]+", "<redacted-path>", text)
    return text


def _redact_payload_value(value: Any, *, _secrets: frozenset[str]) -> Any:
    """Recursively redact secret keys, URLs, bearer tokens, and local paths."""
    from media_catalog.adapters.gelbooru.redaction import REDACTED

    if isinstance(value, dict):
        redacted: dict[str, Any] = {}
        for key, item in value.items():
            key_text = str(key)
            safe_key = (
                _redact_url_query(key_text, _secrets=_secrets)
                if key_text.lower().startswith(("http://", "https://", "ftp://", "ws://", "wss://"))
                else _redact_text_secrets(key_text, _secrets=_secrets)
            )
            if _normalize_key(key_text) in _secrets:
                redacted[safe_key] = REDACTED
            else:
                redacted[safe_key] = _redact_payload_value(item, _secrets=_secrets)
        return redacted
    if isinstance(value, list):
        return [_redact_payload_value(item, _secrets=_secrets) for item in value]
    if isinstance(value, str):
        if value.startswith(("\\\\",)) or (
            value.startswith("/")
            and len(value) > 1
            and any(
                value.startswith(prefix)
                for prefix in ("/home/", "/mnt/", "/Users/", "/root/", "/tmp/", "/var/", "/opt/")
            )
        ):
            return "<redacted-path>"
        return _redact_text_secrets(value, _secrets=_secrets)
    return value


def list_raw_observations(
    database: CatalogDatabase | Path | str,
    *,
    platform: str | None = None,
    object_kind: str | None = None,
    remote_run_id: int | None = None,
    status: str | None = None,
    limit: int = 50,
    after: int | None = None,
) -> dict[str, Any]:
    """Bounded, metadata-only listing of retained raw observations (no BLOBs)."""
    if limit <= 0 or limit > MAX_RAW_LIST_LIMIT:
        raise ValueError(f"limit must be between 1 and {MAX_RAW_LIST_LIMIT}")
    if after is not None and after < 0:
        raise ValueError("after must not be negative")

    clauses = ["ro.raw_observation_id > ?"]
    params: list[object] = [after or 0]
    if platform is not None:
        clauses.append("pl.platform_key = ?")
        params.append(platform)
    if object_kind is not None:
        clauses.append("ro.object_kind = ?")
        params.append(object_kind)
    if remote_run_id is not None:
        clauses.append("ro.remote_run_id = ?")
        params.append(remote_run_id)
    if status is not None:
        clauses.append("ro.status = ?")
        params.append(status)
    params.append(limit + 1)

    with _connection(database) as connection:
        rows = connection.execute(
            f"""SELECT ro.raw_observation_id, ro.raw_payload_id,
                       pl.platform_key AS platform, ro.object_kind, ro.native_id,
                       ro.media_type, ro.source_schema, ro.status, ro.observed_at,
                       ro.import_run_id, ro.remote_run_id, ro.remote_request_id,
                       ro.adapter_version, ro.schema_version,
                       ro.transport_key, ro.transport_version,
                       rp.sha256, rp.byte_size
                  FROM raw_observations ro
                  JOIN raw_payloads rp ON rp.raw_payload_id = ro.raw_payload_id
             LEFT JOIN platforms pl ON pl.platform_id = ro.platform_id
                 WHERE {" AND ".join(clauses)}
                 ORDER BY ro.raw_observation_id
                 LIMIT ?""",
            params,
        ).fetchall()

    has_more = len(rows) > limit
    visible = rows[:limit]
    results = [dict(row) for row in visible]
    return {
        "filters": {
            "platform": platform,
            "object_kind": object_kind,
            "remote_run_id": remote_run_id,
            "status": status,
        },
        "limit": limit,
        "after": after,
        "continuation": int(visible[-1]["raw_observation_id"]) if has_more and visible else None,
        "has_more": has_more,
        "count": len(results),
        "results": results,
    }


def get_raw_observation(
    database: CatalogDatabase | Path | str,
    raw_observation_id: int,
    *,
    max_bytes: int = DEFAULT_RAW_MAX_BYTES,
) -> dict[str, Any] | None:
    """Inspect one raw observation with redacted, size-bounded payload preview."""
    import json

    from media_catalog.adapters.gelbooru.redaction import CREDENTIAL_QUERY_PARAMS
    from media_catalog.remote_sync.request_gate import SECRET_PARAMETER_NAMES

    if raw_observation_id <= 0:
        raise ValueError("raw observation id must be positive")
    if max_bytes <= 0 or max_bytes > MAX_RAW_MAX_BYTES:
        raise ValueError(f"max_bytes must be between 1 and {MAX_RAW_MAX_BYTES}")

    # Load full bytes only for JSON; slice text/xml in SQL; skip binary BLOBs.
    with _connection(database) as connection:
        row = connection.execute(
            """SELECT ro.raw_observation_id, ro.raw_payload_id,
                      pl.platform_key AS platform, ro.object_kind, ro.native_id,
                      ro.media_type, ro.source_schema, ro.status, ro.observed_at,
                      ro.import_run_id, ro.remote_run_id, ro.remote_request_id,
                      ro.adapter_version, ro.schema_version,
                      ro.transport_key, ro.transport_version,
                      rp.sha256, rp.byte_size, length(rp.payload) AS payload_length,
                      CASE
                          WHEN lower(ro.media_type) LIKE '%json%' THEN rp.payload
                          WHEN lower(ro.media_type) LIKE 'text/%'
                            OR lower(ro.media_type) LIKE '%xml%'
                              THEN substr(rp.payload, 1, ?)
                          ELSE NULL
                      END AS payload
                 FROM raw_observations ro
                 JOIN raw_payloads rp ON rp.raw_payload_id = ro.raw_payload_id
            LEFT JOIN platforms pl ON pl.platform_id = ro.platform_id
                WHERE ro.raw_observation_id = ?""",
            (max_bytes, raw_observation_id),
        ).fetchone()
    if row is None:
        return None

    # Keep benign identifier `user_id` visible in JSON dicts; URL query
    # redaction still scrubs `user_id` via sanitize_url().
    secret_keys = frozenset(
        _normalize_key(k)
        for k in (
            *SECRET_PARAMETER_NAMES,
            *(p for p in CREDENTIAL_QUERY_PARAMS if p != "user_id"),
            *_EXTRA_SECRET_KEYS,
        )
    )
    media_type = str(row["media_type"])
    payload_length = int(row["payload_length"])
    result = {
        key: row[key]
        for key in row.keys()  # noqa: SIM118
        if key not in {"payload", "payload_length"}
    }

    if "json" in media_type.lower() and row["payload"] is not None:
        raw_bytes = bytes(row["payload"])
        try:
            decoded = json.loads(raw_bytes.decode("utf-8", errors="replace"))
            sanitized = _redact_payload_value(decoded, _secrets=secret_keys)
            rendered = json.dumps(sanitized, ensure_ascii=False, sort_keys=True, indent=2)
            encoded = rendered.encode("utf-8")
            truncated = len(encoded) > max_bytes
            if truncated:
                result["payload_preview"] = _trim_utf8(encoded, max_bytes)
                result["payload_format"] = "json_truncated"
            else:
                result["payload_preview"] = sanitized
                result["payload_format"] = "json"
            result["truncated"] = truncated
            return result
        except (ValueError, TypeError):
            pass

    if (media_type.lower().startswith("text/") or "xml" in media_type.lower()) and row[
        "payload"
    ] is not None:
        raw_bytes = bytes(row["payload"])
        sliced = _trim_utf8(raw_bytes, max_bytes)
        result["payload_preview"] = _redact_text_secrets(sliced, _secrets=secret_keys)
        result["payload_format"] = "text"
        result["truncated"] = payload_length > max_bytes
        return result

    result["payload_preview"] = None
    result["payload_format"] = "binary"
    result["truncated"] = payload_length > 0
    return result
