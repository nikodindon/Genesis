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
                        "type": "string",
                        "description": "Relative path inside the authorized workspace.",
                    }
                    for name in self.fields
                },
                "required": list(self.fields),
                "additionalProperties": False,
            },
        }

    def validate(self, raw: str) -> dict[str, str]:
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
                not isinstance(value, str) or not 1 <= len(value) <= 256 for value in args.values()
            )
        ):
            raise ValueError("Arguments do not match tool schema")
        if "path" in args and not workspace_path(args["path"]):
            raise ValueError("Invalid workspace path")
        return args
