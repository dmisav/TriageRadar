import asyncio
from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import BaseModel, ConfigDict

from triageradar.models.digest import (
    DigestDocument,
    DigestMetadata,
    DigestStatus,
    DigestWindow,
)
from triageradar.models.triage import TriageDocument
from triageradar.tools.contracts import ToolContract, ToolRegistry
from triageradar.triage import deterministic_fallback, requires_fallback


class ToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str


class ToolOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    result: str


def test_tool_registry_enforces_strict_io_and_read_only_access() -> None:
    async def handler(request: ToolInput) -> dict[str, str]:
        return {"result": request.query}

    registry = ToolRegistry()
    registry.register(
        ToolContract(
            name="lookup",
            description="Read a bounded lookup",
            access="read",
            timeout_seconds=1,
            input_model=ToolInput,
            output_model=ToolOutput,
        ),
        handler,
    )

    call = asyncio.run(registry.call("lookup", {"query": "payments"}))
    assert call.output.result == "payments"
    with pytest.raises(ValueError):
        asyncio.run(registry.call("lookup", {"query": "payments", "write": True}))


def test_tool_registry_blocks_writes_by_default() -> None:
    async def handler(request: ToolInput) -> dict[str, str]:
        return {"result": request.query}

    registry = ToolRegistry()
    registry.register(
        ToolContract(
            name="comment",
            description="Write a comment",
            access="write",
            timeout_seconds=1,
            input_model=ToolInput,
            output_model=ToolOutput,
        ),
        handler,
    )
    with pytest.raises(PermissionError):
        asyncio.run(registry.call("comment", {"query": "approval required"}))


def test_low_confidence_gate_and_deterministic_fallback() -> None:
    now = datetime(2026, 12, 19, tzinfo=UTC)
    digest = DigestDocument(
        generated_at=now,
        run_id="run-1",
        team_id="team",
        window=DigestWindow(start=now, end=now),
        status=DigestStatus(
            overall="healthy",
            degraded=False,
            data_health_banner="healthy",
            source_health=[],
        ),
        metadata=DigestMetadata(
            config_revision="1",
            processor_version="1",
        ),
    )
    fallback = deterministic_fallback(digest, Path("digest.json"), "schema failure")
    assert not requires_fallback(fallback, 0.6)
    assert isinstance(fallback, TriageDocument)
    assert fallback.metadata.evaluation_context == "deterministic-fallback: schema failure"
