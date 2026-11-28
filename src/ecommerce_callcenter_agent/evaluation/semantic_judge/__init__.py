"""Semantic LLM-as-a-judge over simulator and evaluation traces, for C.5 feedback.

Offline by construction: it reads traces that already exist and never joins the agent's
runtime. It is separate from :mod:`ecommerce_callcenter_agent.evaluation.judge`, which is
the organisers' PASS/FAIL harness; this one scores J01-J10 on 0-4, attributes failures, and
hands validated findings to the existing C.5 improvement loops.
"""
from __future__ import annotations

__all__ = ["attribution", "contracts", "evaluator", "evidence", "report", "rubric",
           "trace_adapter"]
