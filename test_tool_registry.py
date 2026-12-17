import unittest

from tool_registry import ToolDenied, ToolInputError, ToolRegistry, ToolSpec, ToolUnavailable


class ToolRegistryTest(unittest.TestCase):
    def setUp(self):
        self.registry = ToolRegistry()
        self.registry.register(ToolSpec(
            id="read", description="Read one item", input_schema={
                "type":"object", "properties":{"id":{"type":"string","minLength":1,"maxLength":10}},
                "required":["id"], "additionalProperties":False},
            output_schema={"type":"object","properties":{"value":{"type":"string"}},"required":["value"],"additionalProperties":False},
            permission="read", risk="read", approval_required=False, timeout_seconds=2,
            employees=frozenset({"pm"}), handler=lambda payload, _context: {"value":payload["id"]}))
        self.registry.register(ToolSpec(
            id="external", description="Disabled external action", input_schema={"type":"object","properties":{},"additionalProperties":False},
            output_schema={"type":"object","properties":{},"additionalProperties":False}, permission="external:write",
            risk="external", approval_required=True, timeout_seconds=2, employees=frozenset({"pm"}), handler=None))

    def test_registered_catalog_is_explicit_and_reports_disabled_integrations(self):
        catalog = {entry["id"]: entry for entry in self.registry.catalog()}
        self.assertTrue(catalog["read"]["available"])
        self.assertFalse(catalog["external"]["available"])
        self.assertTrue(catalog["external"]["approval_required"])

    def test_allowlist_validates_employee_and_schema(self):
        self.assertEqual(self.registry.invoke("read", "pm", {"id":"item"}), {"value":"item"})
        with self.assertRaises(ToolDenied):
            self.registry.invoke("read", "developer", {"id":"item"})
        with self.assertRaises(ToolInputError):
            self.registry.invoke("read", "pm", {"id":"item", "extra":True})
        with self.assertRaises(ToolInputError):
            self.registry.invoke("read", "pm", {"id":""})

    def test_approval_cannot_be_claimed_by_model_or_caller(self):
        with self.assertRaises(ToolDenied):
            self.registry.invoke("external", "pm", {})
        recorded_approvals = {"task-123"}
        approved = ToolRegistry(approval_checker=lambda tool_id, context: tool_id == "external" and context.get("task_id") in recorded_approvals)
        approved.register(self.registry._specs["external"])
        with self.assertRaises(ToolUnavailable):
            approved.invoke("external", "pm", {}, context={"task_id":"task-123"})

    def test_duplicate_tool_ids_are_rejected(self):
        with self.assertRaises(ValueError):
            self.registry.register(self.registry._specs["read"])


if __name__ == "__main__":
    unittest.main()
