"""Versioned prompts (assets/prompts/<name>/vN.toml) and a composer that fails closed.

The system part is fixed per version; the turn part takes exactly the placeholders the caller gives.
An unknown or missing placeholder is an error, never an empty string.
"""
from __future__ import annotations

import string
import tomllib
from pathlib import Path

from pydantic import Field

from simple_rag.contracts import FrozenModel


class PromptError(ValueError):
    """The prompt file and the values given do not match."""


class Prompt(FrozenModel):
    name: str
    version: str
    system: str = Field(min_length=1)
    turn_template: str = Field(min_length=1)

    def compose_turn(self, **values: str) -> str:
        fields = {name for _, name, _, _ in string.Formatter().parse(self.turn_template) if name}
        if fields != set(values):
            raise PromptError(
                f"{self.name}/{self.version} needs {sorted(fields)}, got {sorted(values)}"
            )
        return self.turn_template.format(**values).strip()


def load_prompt(root: Path, name: str, version: str) -> Prompt:
    data = tomllib.loads((root / "assets" / "prompts" / name / f"{version}.toml").read_text())
    system = data["system"]
    text = "\n\n".join(system[key].strip() for key in ("goal", "persona", "instructions"))
    return Prompt(name=name, version=version, system=text, turn_template=data["turn"]["template"])
