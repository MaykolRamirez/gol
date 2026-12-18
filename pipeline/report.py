"""Registro de lo ocurrido en una ejecución (advertencias, métricas) para el resumen de Actions."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field

log = logging.getLogger("gol")


@dataclass
class RunReport:
    warnings: list[str] = field(default_factory=list)
    lines: list[str] = field(default_factory=list)

    def warn(self, msg: str) -> None:
        log.warning(msg)
        self.warnings.append(msg)

    def info(self, msg: str) -> None:
        log.info(msg)
        self.lines.append(msg)

    def to_markdown(self) -> str:
        out = ["## Pronosticador: resumen de la ejecución", ""]
        out += [f"- {line}" for line in self.lines]
        if self.warnings:
            out += ["", "### ⚠️ Advertencias", ""]
            out += [f"- {w}" for w in self.warnings]
        return "\n".join(out) + "\n"

    def write_github_summary(self) -> None:
        path = os.environ.get("GITHUB_STEP_SUMMARY")
        if path:
            with open(path, "a", encoding="utf-8") as fh:
                fh.write(self.to_markdown())
