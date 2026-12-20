"""Strict, bounded contracts for read-only and write-capable tools."""

import asyncio
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

ToolAccess = Literal["read", "write"]


class ToolContract(BaseModel):
    """Machine-checkable metadata shared by every tool adapter."""

    model_config = ConfigDict(extra="forbid", arbitrary_types_allowed=True)

    name: str = Field(min_length=1)
    description: str = Field(min_length=1)
    access: ToolAccess
    timeout_seconds: float = Field(gt=0)
    input_model: type[BaseModel]
    output_model: type[BaseModel]

    def validate_input(self, value: Any) -> BaseModel:
        return self.input_model.model_validate(value)

    def validate_output(self, value: Any) -> BaseModel:
        return self.output_model.model_validate(value)


@dataclass(frozen=True)
class ToolCall:
    """Validated tool result and timing metadata for audit/evaluation."""

    tool_name: str
    output: BaseModel
    duration_ms: int


class ToolRegistry:
    """Invoke registered tools with schema, timeout, and access enforcement."""

    def __init__(self, *, allow_writes: bool = False) -> None:
        self._allow_writes = allow_writes
        self._tools: dict[str, tuple[ToolContract, Any]] = {}

    def register(self, contract: ToolContract, handler: Any) -> None:
        if contract.name in self._tools:
            raise ValueError(f"tool already registered: {contract.name}")
        self._tools[contract.name] = (contract, handler)

    async def call(self, name: str, value: Any) -> ToolCall:
        try:
            contract, handler = self._tools[name]
        except KeyError as exc:
            raise ValueError(f"unknown tool: {name}") from exc
        if contract.access == "write" and not self._allow_writes:
            raise PermissionError(f"write tool disabled: {name}")
        request = contract.validate_input(value)
        started = asyncio.get_running_loop().time()
        result = await asyncio.wait_for(
            handler(request), timeout=contract.timeout_seconds
        )
        output = contract.validate_output(result)
        duration_ms = int((asyncio.get_running_loop().time() - started) * 1000)
        return ToolCall(name, output, duration_ms)
