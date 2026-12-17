"""Small server-side allowlist for TaskFlore's already-wired capabilities.

Tools are invoked only by trusted application code. Model output is never parsed as
an executable tool call, and descriptive employee capabilities do not grant access.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable


class ToolError(RuntimeError):
    pass


class ToolDenied(ToolError):
    pass


class ToolUnavailable(ToolError):
    pass


class ToolInputError(ToolError):
    pass


@dataclass(frozen=True)
class ToolSpec:
    id: str
    description: str
    input_schema: dict
    output_schema: dict
    permission: str
    risk: str
    approval_required: bool
    timeout_seconds: int
    employees: frozenset[str]
    handler: Callable | None


class ToolRegistry:
    """Register explicit handlers, validate both boundaries, and enforce policy."""

    def __init__(self, approval_checker: Callable[[str, dict], bool] | None = None):
        self._specs: dict[str, ToolSpec] = {}
        # Approval is verified against application-owned state, never a model or
        # caller-supplied boolean. With no checker, approval-gated tools fail closed.
        self._approval_checker = approval_checker

    def register(self, spec: ToolSpec) -> None:
        if spec.id in self._specs:
            raise ValueError(f"Duplicate tool identity: {spec.id}")
        if not spec.id or spec.risk not in {"read", "write", "external"} or spec.timeout_seconds < 1:
            raise ValueError("Tool identity, risk, or timeout is invalid.")
        self._specs[spec.id] = spec

    def catalog(self) -> list[dict]:
        return [{
            "id": spec.id,
            "description": spec.description,
            "input_schema": spec.input_schema,
            "output_schema": spec.output_schema,
            "permission": spec.permission,
            "risk": spec.risk,
            "approval_required": spec.approval_required,
            "timeout_seconds": spec.timeout_seconds,
            "employees": sorted(spec.employees),
            "available": spec.handler is not None,
        } for spec in sorted(self._specs.values(), key=lambda value: value.id)]

    def _validate(self, value, schema: dict, where: str) -> None:
        if not isinstance(schema, dict):
            raise ToolInputError(f"{where} schema is invalid.")
        expected = schema.get("type")
        if expected == "object":
            if not isinstance(value, dict):
                raise ToolInputError(f"{where} must be an object.")
            required = schema.get("required", [])
            properties = schema.get("properties", {})
            if not isinstance(properties, dict) or any(key not in value for key in required):
                raise ToolInputError(f"{where} is missing required fields.")
            if schema.get("additionalProperties", False) is False and set(value) - set(properties):
                raise ToolInputError(f"{where} contains unsupported fields.")
            for key, item in value.items():
                if key in properties:
                    self._validate(item, properties[key], f"{where}.{key}")
            return
        if expected == "array":
            if not isinstance(value, list) or len(value) > schema.get("maxItems", 100):
                raise ToolInputError(f"{where} must be a bounded array.")
            item_schema = schema.get("items")
            if item_schema:
                for item in value:
                    self._validate(item, item_schema, f"{where} item")
            return
        if isinstance(expected, list):
            if not any(self._matches(value, kind) for kind in expected):
                raise ToolInputError(f"{where} has an invalid value type.")
            return
        if not self._matches(value, expected):
            raise ToolInputError(f"{where} has an invalid value type.")
        if "enum" in schema and value not in schema["enum"]:
            raise ToolInputError(f"{where} is not an allowed value.")
        if isinstance(value, str):
            if len(value) > schema.get("maxLength", 20_000):
                raise ToolInputError(f"{where} is too long.")
            if schema.get("minLength") and len(value) < schema["minLength"]:
                raise ToolInputError(f"{where} cannot be empty.")
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            if "minimum" in schema and value < schema["minimum"]:
                raise ToolInputError(f"{where} is below its minimum.")
            if "maximum" in schema and value > schema["maximum"]:
                raise ToolInputError(f"{where} exceeds its maximum.")

    @staticmethod
    def _matches(value, expected) -> bool:
        return {
            "string": lambda: isinstance(value, str),
            "integer": lambda: isinstance(value, int) and not isinstance(value, bool),
            "number": lambda: isinstance(value, (int, float)) and not isinstance(value, bool),
            "boolean": lambda: isinstance(value, bool),
            "object": lambda: isinstance(value, dict),
            "array": lambda: isinstance(value, list),
            "null": lambda: value is None,
        }.get(expected, lambda: False)()

    def invoke(self, tool_id: str, employee_id: str, payload: dict, *, context: dict | None = None):
        spec = self._specs.get(tool_id)
        if spec is None:
            raise ToolDenied("The requested tool is not registered.")
        if employee_id not in spec.employees:
            raise ToolDenied("This employee is not authorized to use the tool.")
        trusted_context = context or {}
        if spec.approval_required and not (self._approval_checker and self._approval_checker(tool_id, trusted_context)):
            raise ToolDenied("The operation requires a recorded human approval.")
        if spec.handler is None:
            raise ToolUnavailable("This integration is registered but not configured or activated.")
        self._validate(payload, spec.input_schema, "Tool input")
        result = spec.handler(payload, trusted_context)
        self._validate(result, spec.output_schema, "Tool output")
        return result
