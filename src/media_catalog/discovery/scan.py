from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from media_catalog.links import account_occurrences, post_occurrences
from media_catalog.records import LinkOccurrence

SCAN_SOURCES: tuple[str, ...] = (
    "account_snapshots",
    "account_external_links",
    "posts",
    "attribution_urls",
)


class LinkOccurrenceScanner:
    """Collect link-bearing fields from retained account and post records."""

    def __init__(self, connection: Any) -> None:
        self.connection = connection

    def iter_batches(
        self,
        counts: dict[str, int],
        *,
        batch_size: int = 1000,
        start_source: str = SCAN_SOURCES[0],
        after_id: int = 0,
    ) -> Iterator[tuple[str, int, list[LinkOccurrence]]]:
        """Yield ``(source_name, last_source_id, occurrences)`` in keyset order."""
        if batch_size <= 0:
            raise ValueError("batch_size must be positive")
        if start_source not in SCAN_SOURCES:
            raise ValueError(f"unsupported discovery scan source: {start_source}")
        if after_id < 0:
            raise ValueError("after_id must not be negative")

        start_index = SCAN_SOURCES.index(start_source)
        for index in range(start_index, len(SCAN_SOURCES)):
            source_name = SCAN_SOURCES[index]
            cursor = after_id if index == start_index else 0
            while True:
                rows = self._fetch_batch(source_name, cursor, batch_size)
                if not rows:
                    break
                last_id = int(rows[-1]["_cursor_id"])
                occurrences = self._extract_batch(source_name, rows, counts)
                yield (source_name, last_id, occurrences)
                cursor = last_id

    def _fetch_batch(self, source_name: str, after_id: int, batch_size: int) -> list[Any]:
        if source_name == "account_snapshots":
            return list(
                self.connection.execute(
                    """SELECT account_snapshot_id AS _cursor_id,
                              account_id, account_snapshot_id, observed_at,
                              website_url, profile_url, bio, raw_observation_id
                         FROM account_snapshots
                        WHERE account_snapshot_id > ?
                        ORDER BY account_snapshot_id
                        LIMIT ?""",
                    (after_id, batch_size),
                )
            )
        if source_name == "account_external_links":
            return list(
                self.connection.execute(
                    """SELECT ael.account_external_link_id AS _cursor_id,
                              ael.account_id, ael.source_context, ael.observed_at,
                              ael.raw_observation_id, el.canonical_url
                         FROM account_external_links ael
                         JOIN external_links el ON el.external_link_id = ael.external_link_id
                        WHERE ael.account_external_link_id > ?
                        ORDER BY ael.account_external_link_id
                        LIMIT ?""",
                    (after_id, batch_size),
                )
            )
        if source_name == "posts":
            return list(
                self.connection.execute(
                    """SELECT p.post_id AS _cursor_id,
                              p.post_id, p.canonical_url, p.text_content,
                              COALESCE(ro.observed_at, p.last_seen_at) AS observed_at,
                              p.raw_observation_id, rp.payload
                         FROM posts p
                         LEFT JOIN raw_observations ro
                           ON ro.raw_observation_id = p.raw_observation_id
                         LEFT JOIN raw_payloads rp ON rp.raw_payload_id = ro.raw_payload_id
                        WHERE p.post_id > ?
                        ORDER BY p.post_id
                        LIMIT ?""",
                    (after_id, batch_size),
                )
            )
        return list(
            self.connection.execute(
                """SELECT attribution_url_id AS _cursor_id,
                          attribution_entity_id, url, observed_at, raw_observation_id
                     FROM attribution_urls
                    WHERE attribution_url_id > ?
                      AND (url_kind IS NULL OR url_kind != 'domain')
                    ORDER BY attribution_url_id
                    LIMIT ?""",
                (after_id, batch_size),
            )
        )

    def _extract_batch(
        self, source_name: str, rows: list[Any], counts: dict[str, int]
    ) -> list[LinkOccurrence]:
        occurrences: list[LinkOccurrence] = []
        if source_name == "account_snapshots":
            for row in rows:
                occurrences.extend(account_occurrences(dict(row)))
        elif source_name == "account_external_links":
            for row in rows:
                occurrences.append(
                    LinkOccurrence(
                        "account",
                        int(row["account_id"]),
                        str(row["source_context"]),
                        str(row["canonical_url"]),
                        str(row["observed_at"]),
                        raw_observation_id=row["raw_observation_id"],
                    )
                )
        elif source_name == "posts":
            for row in rows:
                try:
                    occurrences.extend(post_occurrences(dict(row), row["payload"]))
                except (TypeError, ValueError):
                    counts["failed"] += 1
        else:
            for row in rows:
                occurrences.append(
                    LinkOccurrence(
                        "attribution",
                        int(row["attribution_entity_id"]),
                        "attribution.url",
                        str(row["url"]),
                        str(row["observed_at"]),
                        raw_observation_id=(
                            int(row["raw_observation_id"])
                            if row["raw_observation_id"] is not None
                            else None
                        ),
                    )
                )
        return occurrences

    def scan(self, counts: dict[str, int]) -> list[LinkOccurrence]:
        occurrences: list[LinkOccurrence] = []
        for _, _, batch in self.iter_batches(counts):
            occurrences.extend(batch)
        return occurrences
