"""Perceive node — task #4, owner: PhuongThao-2005.

Interface: async perceive_node(state: AgentState) -> dict[str, object].
After the harness owner gate, select the current tokenized customer message and
relevant recent context. Delegate chat cleaning/extraction to perception.perceive,
validate PerceptionResult, and return only its serialized perception update.
Do not mutate state, append the customer message again, or perform identity lookup.
Audio/ASR is outside the current task. This module does not yet implement a node.
"""
