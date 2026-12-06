"""Provider-independent function definitions and strict argument validation."""

import json
import re
from dataclasses import dataclass

MAX_ARGUMENTS = 4096


def workspace_path(path: str) -> bool:
    return path == "." or all(
        re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_. -]{0,100}", part)
        and not re.search(r"secret|credential|token|password|private|api[_-]?key", part, re.I)
        for part in path.split("/")
    )


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    fields: tuple[str, ...] = ()

    def definition(self) -> dict:
        return {
            "name": self.name,
            "description": self.description,
            "parameters": {
                "type": "object",
                "properties": {
                    name: {
                        "type": "array",
                        "items": {"type": "string"},
                        "maxItems": 7,
                        "description": "Relative Python dependency paths, excluding entry.",
                    }
                    if name == "dependencies"
                    else {
                        "type": "string",
                        "description": {
                            "path": "Relative path inside the authorized workspace.",
                            "text": "Complete UTF-8 text, at most 2048 bytes.",
                        }[name],
                    }
                    for name in self.fields
                },
                "required": list(self.fields),
                "additionalProperties": False,
            },
        }

    def validate(self, raw: str) -> dict:
        def object_pairs(pairs):
            result = dict(pairs)
            if len(result) != len(pairs):
                raise ValueError("Duplicate arguments")
            return result

        if len(raw) > MAX_ARGUMENTS:
            raise ValueError("Arguments too large")
        args = json.loads(raw, object_pairs_hook=object_pairs)
        if (
            not isinstance(args, dict)
            or set(args) != set(self.fields)
            or any(
                not isinstance(value, list)
                or len(value) > 7
                or any(
                    not isinstance(path, str)
                    or not 1 <= len(path) <= 256
                    or not workspace_path(path)
                    for path in value
                )
                if name == "dependencies"
                else not isinstance(value, str)
                or not (
                    0 <= len(value.encode()) <= 2048 if name == "text" else 1 <= len(value) <= 256
                )
                for name, value in args.items()
            )
        ):
            raise ValueError("Arguments do not match tool schema")
        if "path" in args and not workspace_path(args["path"]):
            raise ValueError("Invalid workspace path")
        return args
