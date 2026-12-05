"""Explicit, deterministic authorization; no model input changes this policy."""

import sys
from dataclasses import dataclass

from genesis.tools.registry import DISABLED, SPECS, WORKSPACE_TOOLS


@dataclass(frozen=True)
class Policy:
    workspace: bool = False

    def availability(self, name: str) -> str:
        if name not in SPECS or name in DISABLED or not sys.platform.startswith("linux"):
            return "disabled"
        if name in WORKSPACE_TOOLS and not self.workspace:
            return "disabled (requires an authorized isolated workspace)"
        if name in {"system_info", "disk_info"}:
            return "allowed (coarse facts)"
        return "confirmation required (read and share)"

    def definitions(self, *, coarse_only: bool = False) -> tuple[dict, ...]:
        return tuple(
            spec.definition()
            for name, spec in SPECS.items()
            if not self.availability(name).startswith("disabled")
            and (not coarse_only or name in {"system_info", "disk_info"})
        )
