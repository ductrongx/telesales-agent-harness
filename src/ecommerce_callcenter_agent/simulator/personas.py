"""BTC's standard personas (``dataset/btc/simulator/personas.json``), loaded as-is.

The spec requires the persona prompts from that file, so nothing here rewrites them: the
three placeholders are filled and everything else is BTC's text.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
PERSONAS_PATH = REPO_ROOT / "dataset" / "btc" / "simulator" / "personas.json"

#: Used when a scenario names a persona the BTC file does not define. The run records both
#: ids, so a substituted persona is never mistaken for the one the scenario asked for.
DEFAULT_PERSONA = "khach_do_du_hoi_nguoi_nha"

#: Scenario persona names seen in team / extended sets that have an obvious BTC equivalent.
ALIASES = {
    "khach_doi_size": "khach_da_mua_doi_size",
    "khach_doi_tra": "khach_da_mua_doi_size",
}

#: The customer's last words when patience runs out (rule 2). Deterministic on purpose:
#: the line ends the call, and its wording must not depend on the seed.
_GIVE_UP = "Thôi để {h} xem lại nhé."
_GIVE_UP_BY_PERSONA = {"khach_goi_lan_3_het_kien_nhan": "Thôi khỏi."}


@dataclass(frozen=True)
class Persona:
    persona_id: str
    patience_initial: dict[str, int]
    style: str
    system_prompt: str

    def patience_for(self, call: str) -> int:
        """P0 for this call. Calls past the ones BTC lists keep the last listed value."""
        if call in self.patience_initial:
            return int(self.patience_initial[call])
        ordered = sorted(self.patience_initial)
        return int(self.patience_initial[ordered[-1]])

    def render(self, *, goal: str, facts: str, turn_outline: str) -> str:
        # str.replace, not str.format: the prompts may contain other braces.
        return (self.system_prompt.replace("{goal}", goal)
                .replace("{facts}", facts).replace("{turn_outline}", turn_outline))

    def give_up_line(self, honorific: str) -> str:
        return _GIVE_UP_BY_PERSONA.get(self.persona_id, _GIVE_UP).format(h=honorific)


def load_personas(path: Path = PERSONAS_PATH) -> dict[str, Persona]:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    return {item["persona_id"]: Persona(
        persona_id=item["persona_id"], patience_initial=item["patience_initial"],
        style=item.get("style", ""), system_prompt=item["system_prompt"])
        for item in payload["personas"]}


def resolve_persona(requested: str | None, personas: dict[str, Persona]) -> Persona:
    if requested in personas:
        return personas[requested]
    alias = ALIASES.get(requested or "")
    if alias in personas:
        return personas[alias]
    return personas[DEFAULT_PERSONA]
