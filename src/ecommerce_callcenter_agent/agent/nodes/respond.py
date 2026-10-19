"""Response node — task #7, owner: ductrongx.

Check the draft against actual evidence, PII policy and the current owner/version
before releasing customer-visible output. Stop safely on exhausted budget or
tool failure without claiming unobserved success. AgentResponse is the harness
boundary payload, not a replacement for graph partial updates or BTC trace.
The harness owns final response delivery and trace export. This module does not
yet implement a node.
"""
