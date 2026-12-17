"""Validate submitted values against the widget's own field definitions."""
import re

EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[^@\s.]{2,24}$")


class FieldErrors(Exception):
    def __init__(self, errors: list[dict]):
        super().__init__("invalid fields")
        self.errors = errors


def clean_fields(widget: dict, values: dict[str, str]) -> dict[str, str]:
    specs = {f["name"]: f for f in widget["fields"]}
    errors = []
    for name in values:
        if name not in specs:
            errors.append({"field": f"fields.{name}", "problem": "unknown field for this widget"})
    clean = {}
    for name, spec in specs.items():
        raw = values.get(name, "")
        if not isinstance(raw, str):
            errors.append({"field": f"fields.{name}", "problem": "must be a string"})
            continue
        v = raw.strip()
        if not v:
            if spec["required"]:
                errors.append({"field": f"fields.{name}", "problem": "is required"})
            continue
        if len(v) > spec["max_length"]:
            errors.append({"field": f"fields.{name}", "problem": f"is longer than {spec['max_length']} characters"})
            continue
        if spec["type"] == "email" and not EMAIL.match(v):
            errors.append({"field": f"fields.{name}", "problem": "is not a valid email address"})
            continue
        if spec["type"] != "textarea" and any(ord(c) < 32 for c in v):
            errors.append({"field": f"fields.{name}", "problem": "contains control characters"})
            continue
        clean[name] = v
    if errors:
        raise FieldErrors(errors)
    return clean
