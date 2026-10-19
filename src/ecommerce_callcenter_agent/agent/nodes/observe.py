"""Observation node — task #7, owner: ductrongx.

Match real tool outcomes to runtime call IDs, filter internal/PII fields, and
produce valid ToolMessages paired with the assistant calls. Update per-turn
BTC-shaped tool_calls from the same executions: omit result when absent, preserve
an actual JSON null, and never add runtime status/IDs to trace items. Return
control to planning within the common loop/deadline budget. Coordinate the
executor handoff with tool.py. This module does not yet implement a node.
"""
