"""Describe Python functions to the model and run the calls it requests."""
import inspect
import re
import types
from collections.abc import Callable, Iterable
from typing import Any, Literal, Union, get_args, get_origin, get_type_hints

JSON_TYPES = {
    str: "string",
    int: "integer",
    float: "number",
    bool: "boolean",
    list: "array",
    dict: "object",
    type(None): "null",
}


def type_to_schema(annotation: Any) -> dict[str, Any]:
    origin, args = get_origin(annotation), get_args(annotation)

    if origin in (Union, types.UnionType):
        return _union_schema([type_to_schema(arg) for arg in args])
    if origin is Literal:
        names = list(dict.fromkeys(type_to_schema(type(value))["type"] for value in args))
        return {"type": names[0] if len(names) == 1 else names, "enum": list(args)}
    if origin is list:
        return {"type": "array", "items": type_to_schema(args[0])}
    if origin is dict:
        return {"type": "object"}
    if annotation in JSON_TYPES:
        return {"type": JSON_TYPES[annotation]}
    raise ValueError(f"Unsupported tool parameter type: {annotation}")


def _union_schema(options: list[dict[str, Any]]) -> dict[str, Any]:
    names: list[str] = []
    for option in options:
        names += [option["type"]] if isinstance(option["type"], str) else option["type"]
    schema: dict[str, Any] = {"type": list(dict.fromkeys(names))}

    items = [option["items"] for option in options if "items" in option]
    if len(items) == 1:
        schema["items"] = items[0]
    # An enum restricts the whole value, so every option must have fixed values.
    if any("enum" in option for option in options) and all(
        "enum" in option or option["type"] == "null" for option in options
    ):
        schema["enum"] = [value for option in options for value in option.get("enum", [None])]
    return schema


def matches(value: Any, annotation: Any) -> bool:
    """Check a JSON value against a type hint supported by type_to_schema."""
    origin, args = get_origin(annotation), get_args(annotation)

    if origin in (Union, types.UnionType):
        return any(matches(value, arg) for arg in args)
    if origin is Literal:
        return any(type(value) is type(arg) and value == arg for arg in args)
    if origin is list:
        return isinstance(value, list) and all(matches(item, args[0]) for item in value)
    if origin is dict:
        return isinstance(value, dict)
    if annotation is float:
        return type(value) in (int, float)
    # Exact match: in Python a bool is also an int, but not in JSON.
    return type(value) is annotation


def function_to_schema(func: Callable[..., Any]) -> dict[str, Any]:
    hints = get_type_hints(func)
    description, _, args_section = (inspect.getdoc(func) or "").partition("Args:")
    arg_descriptions = dict(re.findall(r"^[ \t]*(\w+):[ \t]*(.+)", args_section, re.MULTILINE))

    properties = {}
    required = []
    for name, param in inspect.signature(func).parameters.items():
        if name not in hints:
            raise ValueError(f"Missing type hint: {func.__name__}({name})")
        properties[name] = {
            **type_to_schema(hints[name]),
            "description": arg_descriptions.get(name, ""),
        }
        if param.default is inspect.Parameter.empty:
            required.append(name)
        else:
            properties[name]["default"] = param.default

    return {
        "type": "function",
        "function": {
            "name": func.__name__,
            "description": description.strip(),
            "parameters": {"type": "object", "properties": properties, "required": required},
        },
    }


class Notice(str):
    """A result shown to the user as it is, whatever the model says about it."""


class ToolRegistry:
    """The tools available to the model. Only the functions listed here can be called."""

    def __init__(self, functions: Iterable[Callable[..., Any]], private: Iterable[Callable[..., Any]] = ()):
        private = list(private)
        # Tools that handle personal data, blocked while web content is being used.
        self.private = {func.__name__ for func in private}
        self._functions: dict[str, Callable[..., Any]] = {}
        self.schemas: list[dict[str, Any]] = []
        for func in [*functions, *private]:
            if func.__name__ in self._functions:
                raise ValueError(f"Duplicate tool: {func.__name__}")
            self._functions[func.__name__] = func
            self.schemas.append(function_to_schema(func))

    def execute(self, name: str, arguments: dict[str, Any]) -> Any:
        if name not in self._functions:
            raise ValueError(f"Unknown tool: {name}")
        if not isinstance(arguments, dict):
            raise ValueError("Tool arguments must be an object")

        func = self._functions[name]
        bound = inspect.signature(func).bind(**arguments)
        hints = get_type_hints(func)
        for argument, value in bound.arguments.items():
            if not matches(value, hints[argument]):
                raise ValueError(f"Invalid type for argument: {argument}")
        return func(**arguments)
