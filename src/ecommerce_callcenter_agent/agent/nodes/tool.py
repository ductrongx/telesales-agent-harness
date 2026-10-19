"""Tool execution node — task #7, owner: ductrongx.

Validate proposed calls, schema, scope and remaining budget before execution via
the shared MCP client. Resolve authorized PII tokens only at the trusted boundary;
use call_date for date-sensitive tools. Preserve runtime call IDs for matching
observations. CRM lookup belongs to the trusted identity path, not unrestricted
planner tools. Never fabricate a result or replay an uncertain write blindly.
The executor handoff must match the harness. This module does not yet implement a node.
"""
