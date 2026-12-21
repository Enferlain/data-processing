from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Protocol

from media_catalog.adapters import (
    Adapter,
    AdapterFailure,
    AdapterOperation,
    AdapterOutcome,
    Continuation,
    ResponseEnvelope,
    adapter_transport_identity,
    validate_transport_pair,
)
from media_catalog.database import CatalogDatabase
from media_catalog.persistence.writer import CatalogWriter
from media_catalog.records import (
    RawRecord,
    RemoteCheckpointRecord,
    RemoteRequestRecord,
    RemoteRunRecord,
)

from .budget import BudgetExhausted, BudgetTracker, SyncLimits
from .executor import BoundedRemoteExecutor, RetainedPage
from .persistence import NormalizedPageWriter, NormalizedWriteResult


def _now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


@dataclass(frozen=True, slots=True)
class SyncResult:
    remote_run_id: int
    platform: str
    operation: str
    target: str
    status: str
    outcome: str
    request_count: int
    page_count: int
    record_count: int
    resumed_from_run_id: int | None = None
    budget_boundary: str | None = None
    retry_after: str | None = None
    diagnostic: str | None = None

    def as_dict(self) -> dict[str, object]:
        return {
            "remote_run_id": self.remote_run_id,
            "platform": self.platform,
            "operation": self.operation,
            "target": self.target,
            "status": self.status,
            "outcome": self.outcome,
            "request_count": self.request_count,
            "page_count": self.page_count,
            "record_count": self.record_count,
            "resumed_from_run_id": self.resumed_from_run_id,
            "budget_boundary": self.budget_boundary,
            "retry_after": self.retry_after,
            "diagnostic": self.diagnostic,
        }


class OriginRunBinder(Protocol):
    def __call__(self, writer: CatalogWriter, remote_run_id: int, created_at: str) -> object: ...


class OriginPageRecorder(Protocol):
    def __call__(
        self,
        writer: CatalogWriter,
        binding: object,
        retained_page: RetainedPage,
        write_result: NormalizedWriteResult,
    ) -> None: ...


@dataclass(frozen=True, slots=True)
class RemoteSyncOrigin:
    """Internal origin hooks executed inside remote-run/page transactions."""

    kind: str
    reference: str
    bind_run: OriginRunBinder = field(repr=False)
    record_page: OriginPageRecorder = field(repr=False)


class MetadataSyncService:
    """Bounded metadata-only synchronization facade."""

    def __init__(
        self,
        database: CatalogDatabase,
        adapter: Adapter,
        *,
        minimum_interval_seconds: float = 1.0,
        maximum_retries: int = 2,
        monotonic: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], str] = _now,
    ) -> None:
        self.database = database
        self.adapter = adapter
        self.transport_key, self.transport_version = adapter_transport_identity(adapter)
        self.writer = CatalogWriter(database)
        self.page_writer = NormalizedPageWriter(self.writer)
        self.minimum_interval_seconds = minimum_interval_seconds
        self.maximum_retries = maximum_retries
        self.monotonic = monotonic
        self.sleep = sleep
        self.clock = clock

    def synchronize(
        self,
        operation: AdapterOperation,
        target: str,
        *,
        limits: SyncLimits,
        resume_from_run_id: int | None = None,
        origin: RemoteSyncOrigin | None = None,
    ) -> SyncResult:
        continuation = self._resume_continuation(
            resume_from_run_id, operation=operation, target=target
        )
        started_at = self.clock()
        origin_binding: object | None = None
        with self.database.transaction():
            run_id = self.writer.begin_remote_run(
                RemoteRunRecord(
                    platform=self.adapter.instance_key,
                    operation=operation.value,
                    target=target,
                    adapter_version=self.adapter.adapter_version,
                    schema_version=self.adapter.schema_version,
                    request_budget=limits.requests,
                    page_budget=limits.pages,
                    record_budget=limits.records,
                    time_budget_seconds=max(1, int(limits.elapsed_seconds)),
                    started_at=started_at,
                    resumed_from_run_id=resume_from_run_id,
                    origin_kind=origin.kind if origin is not None else None,
                    origin_reference=origin.reference if origin is not None else None,
                    transport_key=self.transport_key,
                    transport_version=self.transport_version,
                )
            )
            if origin is not None:
                origin_binding = origin.bind_run(self.writer, run_id, started_at)
        executor = BoundedRemoteExecutor(
            self.adapter,
            operation,
            target,
            limits=limits,
            continuation=continuation,
            retain_response=lambda response, attempt: self._retain_response(
                run_id, attempt, response, target
            ),
            commit_page=lambda page, budget: self._commit_page(
                run_id,
                operation,
                target,
                page,
                budget,
                origin=origin,
                origin_binding=origin_binding,
            ),
            minimum_interval_seconds=self.minimum_interval_seconds,
            maximum_retries=self.maximum_retries,
            monotonic=self.monotonic,
            sleep=self.sleep,
        )
        try:
            execution = executor.execute()
            return self._finish(
                run_id,
                operation,
                target,
                execution.budget,
                status="complete",
                outcome=AdapterOutcome.SUCCESS,
                resumed_from_run_id=resume_from_run_id,
            )
        except BudgetExhausted as error:
            return self._finish(
                run_id,
                operation,
                target,
                executor.budget,
                status="paused",
                outcome=error.outcome,
                resumed_from_run_id=resume_from_run_id,
                budget_boundary=error.boundary,
                diagnostic=error.public_message,
            )
        except AdapterFailure as error:
            return self._finish(
                run_id,
                operation,
                target,
                executor.budget,
                status="failed",
                outcome=error.outcome,
                resumed_from_run_id=resume_from_run_id,
                retry_after=error.retry_at,
                diagnostic=error.public_message,
            )
        except ValueError as error:
            # Adapter request validation (e.g. an incompatible continuation
            # version or scope) is a permanent local contract failure, never a
            # transient provider fault.  Record the run failed with the root
            # cause visible, then propagate so the caller cannot mistake it
            # for a retryable outcome.
            result = self._finish(
                run_id,
                operation,
                target,
                executor.budget,
                status="failed",
                outcome=AdapterOutcome.LOCAL_PERSISTENCE,
                resumed_from_run_id=resume_from_run_id,
                diagnostic=f"metadata request validation failed: {error}"[:200],
            )
            raise RuntimeError(result.diagnostic) from error
        except Exception as error:
            result = self._finish(
                run_id,
                operation,
                target,
                executor.budget,
                status="failed",
                outcome=AdapterOutcome.LOCAL_PERSISTENCE,
                resumed_from_run_id=resume_from_run_id,
                diagnostic=f"local metadata persistence failed ({type(error).__name__})",
            )
            raise RuntimeError(result.diagnostic) from error

    def _commit_page(
        self,
        run_id: int,
        operation: AdapterOperation,
        target: str,
        retained_page: RetainedPage,
        budget: BudgetTracker,
        *,
        origin: RemoteSyncOrigin | None = None,
        origin_binding: object | None = None,
    ) -> None:
        page = retained_page.page
        response = retained_page.response
        with self.database.transaction():
            write_result = self.page_writer.write_with_result(
                page,
                observed_at=response.observed_at,
                raw_observation_id=retained_page.raw_observation_id,
                adapter_version=response.adapter_version,
            )
            if origin is not None:
                if origin_binding is None:
                    raise RuntimeError("remote sync origin has no run binding")
                origin.record_page(
                    self.writer,
                    origin_binding,
                    retained_page,
                    write_result,
                )
            budget.commit_page(page.record_count)
            if page.continuation is not None:
                self.writer.save_remote_checkpoint(
                    RemoteCheckpointRecord(
                        remote_run_id=run_id,
                        operation=operation.value,
                        target=target,
                        continuation_adapter=page.continuation.adapter,
                        continuation_version=page.continuation.version,
                        continuation_json=page.continuation.to_json(),
                        last_page_identity=response.request_identity,
                        page_count=budget.pages,
                        committed_at=self.clock(),
                        transport_key=self.transport_key,
                        transport_version=self.transport_version,
                    )
                )

    def _retain_response(
        self,
        run_id: int,
        attempt: int,
        response: ResponseEnvelope,
        target: str,
    ) -> int:
        transport_key, transport_version = validate_transport_pair(
            response.transport_key, response.transport_version
        )
        if (transport_key, transport_version) != (self.transport_key, self.transport_version):
            raise ValueError("response transport identity is incompatible with this adapter")
        outcome = _response_outcome(response.status_code)
        with self.database.transaction():
            request_id = self.writer.record_remote_request(
                RemoteRequestRecord(
                    remote_run_id=run_id,
                    attempt_number=attempt,
                    request_identity=response.request_identity,
                    operation=response.operation.value,
                    target=target,
                    outcome=outcome.value,
                    request_started_at=response.observed_at,
                    status_code=response.status_code,
                    response_adapter_version=response.adapter_version,
                    response_schema_version=response.schema_version,
                    media_type=response.headers.get("content-type", "application/json").split(
                        ";", 1
                    )[0],
                    response_size=len(response.payload),
                    response_observed_at=response.observed_at,
                    request_finished_at=response.observed_at,
                    transport_key=transport_key,
                    transport_version=transport_version,
                )
            )
            return self.writer.store_raw(
                RawRecord(
                    payload=response.payload,
                    media_type=response.headers.get("content-type", "application/json").split(
                        ";", 1
                    )[0],
                    object_kind=_operation_object_kind(response.operation),
                    native_id=target,
                    observed_at=response.observed_at,
                    platform=self.adapter.instance_key,
                    adapter_version=response.adapter_version,
                    schema_version=response.schema_version,
                    status=str(response.status_code),
                    transport_key=transport_key,
                    transport_version=transport_version,
                ),
                remote_run_id=run_id,
                remote_request_id=request_id,
            )

    def _resume_continuation(
        self,
        parent_id: int | None,
        *,
        operation: AdapterOperation,
        target: str,
    ) -> Continuation | None:
        if parent_id is None:
            return None
        row = self.database.connection.execute(
            """SELECT rr.platform_id, rr.operation, rr.target, rr.adapter_version,
                      rr.schema_version, rr.transport_key, rr.transport_version,
                      rc.transport_key AS checkpoint_transport_key,
                      rc.transport_version AS checkpoint_transport_version,
                      rr.status, rc.continuation_json
               FROM remote_runs rr
               JOIN remote_checkpoints rc ON rc.remote_run_id = rr.remote_run_id
               WHERE rr.remote_run_id = ?
               ORDER BY rc.remote_checkpoint_id DESC LIMIT 1""",
            (parent_id,),
        ).fetchone()
        if row is None or row["status"] not in {"paused", "complete"}:
            raise ValueError("resume run has no committed checkpoint")
        platform_id = self.writer.platform_id(self.adapter.instance_key)
        compatible = (
            int(row["platform_id"]) == platform_id
            and row["operation"] == operation.value
            and row["target"] == target
            and row["adapter_version"] == self.adapter.adapter_version
            and row["schema_version"] == self.adapter.schema_version
            and (row["transport_key"], row["transport_version"])
            == (self.transport_key, self.transport_version)
            and (row["checkpoint_transport_key"], row["checkpoint_transport_version"])
            == (self.transport_key, self.transport_version)
        )
        if not compatible:
            raise ValueError("resume checkpoint is incompatible with this adapter request")
        return Continuation.from_json(row["continuation_json"])

    def _finish(
        self,
        run_id: int,
        operation: AdapterOperation,
        target: str,
        budget: BudgetTracker,
        *,
        status: str,
        outcome: AdapterOutcome,
        resumed_from_run_id: int | None,
        budget_boundary: str | None = None,
        retry_after: str | None = None,
        diagnostic: str | None = None,
    ) -> SyncResult:
        with self.database.transaction():
            self.writer.finish_remote_run(
                run_id,
                status=status,
                outcome=outcome.value,
                request_count=budget.requests,
                page_count=budget.pages,
                record_count=budget.records,
                finished_at=self.clock(),
                budget_boundary=budget_boundary,
                retry_after=retry_after,
                diagnostic=diagnostic,
            )
        return SyncResult(
            remote_run_id=run_id,
            platform=self.adapter.instance_key,
            operation=operation.value,
            target=target,
            status=status,
            outcome=outcome.value,
            request_count=budget.requests,
            page_count=budget.pages,
            record_count=budget.records,
            resumed_from_run_id=resumed_from_run_id,
            budget_boundary=budget_boundary,
            retry_after=retry_after,
            diagnostic=diagnostic,
        )


def _response_outcome(status: int) -> AdapterOutcome:
    if 200 <= status < 300:
        return AdapterOutcome.SUCCESS
    if status == 401:
        return AdapterOutcome.AUTHENTICATION_REQUIRED
    if status == 403:
        return AdapterOutcome.AUTHORIZATION_DENIED
    if status == 404:
        return AdapterOutcome.UNAVAILABLE
    if status == 410:
        return AdapterOutcome.DELETED
    if status == 429:
        return AdapterOutcome.RATE_LIMITED
    if status >= 500:
        return AdapterOutcome.TRANSIENT_PROVIDER
    return AdapterOutcome.MALFORMED_RESPONSE


def _operation_object_kind(operation: AdapterOperation) -> str:
    return {
        AdapterOperation.FETCH_ACCOUNT: "account",
        AdapterOperation.FETCH_POST: "post",
        AdapterOperation.LIST_ACCOUNT_POSTS: "post",
        AdapterOperation.LIST_RELATED_POSTS: "post",
        AdapterOperation.FETCH_ATTRIBUTION: "attribution",
        AdapterOperation.FETCH_TAG: "tag",
        AdapterOperation.FETCH_TAG_ALIAS: "tag_alias",
        AdapterOperation.FETCH_POOL: "pool",
    }[operation]
