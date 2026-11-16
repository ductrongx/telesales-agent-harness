"""Read-only runtime facade over a pinned immutable release."""
from __future__ import annotations

from ecommerce_callcenter_agent.improvement.exemplars import prompt_block, retrieve
from ecommerce_callcenter_agent.improvement.store import ImprovementStore


class ImprovementService:
    def __init__(self, store: ImprovementStore, release_id: str | None = None):
        self.store = store
        self.release_id, self.manifest = store.pinned_release(release_id)

    def retrieve_for_turn(self, text: str) -> tuple[str | None, list[str]]:
        if not self.manifest:
            return None, []
        from ecommerce_callcenter_agent.improvement.models import Exemplar
        bank = [Exemplar.model_validate(item) for item in self.manifest["exemplars"]]
        exemplars = retrieve(bank, text, limit=1)
        if not exemplars:
            return None, []
        return prompt_block(exemplars), [item.id for item in exemplars]

