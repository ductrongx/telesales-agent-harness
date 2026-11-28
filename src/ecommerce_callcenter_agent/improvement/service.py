"""Read-only runtime facade over a pinned immutable release."""
from __future__ import annotations

from ecommerce_callcenter_agent.improvement.exemplars import prompt_block, retrieve
from ecommerce_callcenter_agent.improvement.lessons import retrieve_skills, skill_prompt_block
from ecommerce_callcenter_agent.improvement.store import ImprovementStore


class ImprovementService:
    def __init__(self, store: ImprovementStore, release_id: str | None = None):
        self.store = store
        self.release_id, self.manifest = store.pinned_release(release_id)

    def retrieve_for_turn(self, text: str) -> tuple[str | None, list[str]]:
        if not self.manifest:
            return None, []
        from ecommerce_callcenter_agent.improvement.models import ApprovedSkill, Exemplar

        blocks: list[str] = []
        matched_ids: list[str] = []

        raw_exemplars = self.manifest.get("exemplars") or []
        if raw_exemplars:
            bank = [Exemplar.model_validate(item) for item in raw_exemplars]
            exemplars = retrieve(bank, text, limit=1)
            if exemplars:
                blocks.append(prompt_block(exemplars))
                matched_ids.extend(item.id for item in exemplars)

        raw_skills = self.manifest.get("skills") or []
        if raw_skills:
            skill_bank = [ApprovedSkill.model_validate(item) for item in raw_skills]
            skills = retrieve_skills(skill_bank, text, limit=2)
            if skills:
                blocks.append(skill_prompt_block(skills))
                matched_ids.extend(item.id for item in skills)

        if not blocks:
            return None, []
        return "\n\n".join(blocks), matched_ids

