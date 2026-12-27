"""Shared safety primitives for remote metadata synchronization."""

from .budget import BudgetExhausted, BudgetTracker, SyncLimits
from .credentials import (
    EnvironmentCredentialResolver,
)
from .executor import (
    BoundedRemoteExecutor,
    RetainedPage,
)
from .pools import backfill_post_pools
from .reprocess import execute_reprocess, plan_reprocess
from .request_gate import RequestGate, sanitize_transport_error, semantic_request_identity
from .service import MetadataSyncService, SyncResult

__all__ = [
    "BoundedRemoteExecutor",
    "BudgetExhausted",
    "BudgetTracker",
    "EnvironmentCredentialResolver",
    "MetadataSyncService",
    "RequestGate",
    "RetainedPage",
    "SyncLimits",
    "SyncResult",
    "backfill_post_pools",
    "execute_reprocess",
    "plan_reprocess",
    "sanitize_transport_error",
    "semantic_request_identity",
]
