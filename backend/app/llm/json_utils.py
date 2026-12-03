import re
from typing import Any, get_args, get_origin

from pydantic import BaseModel

_SCALARS = {str: "string", int: "integer", float: "number", bool: "boolean"}


def extract_json(text: str) -> str:
    """Pull the JSON object out of a model reply that may contain fences or thinking."""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL)
    if fenced:
        text = fenced.group(1)
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end < start:
        raise ValueError("no JSON object found in the reply")
    return text[start : end + 1]


def schema_skeleton(model: type[BaseModel]) -> dict[str, Any]:
    """A compact, example-shaped description of a schema.

    Small models follow `{"title": "string - catchy game title"}` far more reliably
    than a full JSON Schema document.
    """
    return {name: _describe(f.annotation, f.description) for name, f in model.model_fields.items()}


def _describe(annotation: Any, description: str | None) -> Any:
    if get_origin(annotation) is list:
        (item,) = get_args(annotation)
        return [_describe(item, description)]
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return schema_skeleton(annotation)
    name = _SCALARS.get(annotation, "string")
    return f"{name} - {description}" if description else name


def list_length_rules(model: type[BaseModel], prefix: str = "") -> list[str]:
    """Human-readable item-count limits, e.g. 'mechanics: 3 to 8 items'."""
    rules: list[str] = []
    for name, f in model.model_fields.items():
        path = f"{prefix}{name}"
        lo = next((m.min_length for m in f.metadata if hasattr(m, "min_length")), None)
        hi = next((m.max_length for m in f.metadata if hasattr(m, "max_length")), None)
        if get_origin(f.annotation) is list and (lo or hi):
            if lo and hi:
                rules.append(f"{path}: {lo} to {hi} items")
            elif hi:
                rules.append(f"{path}: at most {hi} items")
            else:
                rules.append(f"{path}: at least {lo} items")
        if isinstance(f.annotation, type) and issubclass(f.annotation, BaseModel):
            rules += list_length_rules(f.annotation, f"{path}.")
        elif get_origin(f.annotation) is list:
            (item,) = get_args(f.annotation)
            if isinstance(item, type) and issubclass(item, BaseModel):
                rules += list_length_rules(item, f"{path}[].")
    return rules


def short_validation_error(error: Exception, limit: int = 600) -> str:
    return str(error).replace("\n", " ")[:limit]
