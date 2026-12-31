import unittest
from typing import Literal

from teleqwen.agent.tool_registry import ToolRegistry, function_to_schema, matches
from teleqwen.agent.tools.current_time import current_time


def repeat_text(text: str, count: int = 2) -> str:
    """Repeat a text.

    Args:
        text: The text.
        count: How many times.
    """
    return text * count


class ToolRegistryTests(unittest.TestCase):
    def setUp(self):
        self.registry = ToolRegistry([current_time, repeat_text])

    def test_valid_arguments_are_accepted(self):
        self.assertEqual(self.registry.execute("repeat_text", {"text": "hello", "count": 2}), "hellohello")

    def test_incompatible_arguments_are_rejected(self):
        for value in ["2", True, 2.5, None, [], {}]:
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "Invalid type"):
                self.registry.execute("repeat_text", {"text": "hello", "count": value})

    def test_missing_and_extra_arguments_are_rejected(self):
        for arguments in [{"count": 2}, {"text": "hello", "count": 2, "extra": 4}]:
            with self.subTest(arguments=arguments), self.assertRaises(TypeError):
                self.registry.execute("repeat_text", arguments)

    def test_arguments_must_be_an_object(self):
        for arguments in [None, [], "{}"]:
            with self.subTest(arguments=arguments), self.assertRaisesRegex(ValueError, "must be an object"):
                self.registry.execute("current_time", arguments)

    def test_unknown_and_duplicate_tools_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "Unknown tool"):
            self.registry.execute("unknown", {})
        with self.assertRaisesRegex(ValueError, "Duplicate tool: repeat_text"):
            ToolRegistry([repeat_text, repeat_text])

    def test_time_tool_accepts_no_arguments(self):
        self.assertIsInstance(self.registry.execute("current_time", {}), str)

    def test_types(self):
        for annotation, valid, invalid in [
            (float, [2, 2.5], [True, "2", None]),
            (int, [2], [True, 2.5]),
            (bool, [True], [1]),
            (int | None, [1, None], ["1", True, 1.5]),
            (Literal["a", 1], ["a", 1], ["b", True, None]),
            (Literal["a"] | None, ["a", None], ["b"]),
            (list[str], [[], ["a"]], [["a", 1], "a", None]),
            (list[int | None], [[1, None]], [["a"]]),
            (list, [[1, "a"]], ["a"]),
            (dict[str, int], [{}], [[]]),
        ]:
            for value in valid:
                with self.subTest(annotation=annotation, value=value):
                    self.assertTrue(matches(value, annotation))
            for value in invalid:
                with self.subTest(annotation=annotation, value=value):
                    self.assertFalse(matches(value, annotation))

    def test_schema(self):
        self.assertEqual(function_to_schema(repeat_text), {"type": "function", "function": {
            "name": "repeat_text",
            "description": "Repeat a text.",
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {"type": "string", "description": "The text."},
                    "count": {"type": "integer", "description": "How many times.", "default": 2},
                },
                "required": ["text"],
            },
        }})

    def test_parameter_schemas(self):
        for annotation, expected in [
            (list[str], {"type": "array", "items": {"type": "string"}}),
            (int | None, {"type": ["integer", "null"]}),
            (list[int] | None, {"type": ["array", "null"], "items": {"type": "integer"}}),
            (Literal["a", "b"], {"type": "string", "enum": ["a", "b"]}),
            (Literal["a"] | None, {"type": ["string", "null"], "enum": ["a", None]}),
            (Literal["a"] | int, {"type": ["string", "integer"]}),
        ]:
            def tool(value):
                pass
            tool.__annotations__ = {"value": annotation}
            with self.subTest(annotation=annotation):
                schema = function_to_schema(tool)["function"]["parameters"]["properties"]["value"]
                self.assertEqual(schema, {**expected, "description": ""})

    def test_unsupported_parameters_are_rejected_at_startup(self):
        def unsupported(value: tuple[int, int]):
            pass

        def missing(value):
            pass
        for tool, message in [(unsupported, "Unsupported"), (missing, "Missing type hint")]:
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                ToolRegistry([tool])
