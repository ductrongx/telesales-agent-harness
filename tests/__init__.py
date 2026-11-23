"""Test package."""
from ecommerce_callcenter_agent import process_guard

# Servers and helpers a test starts die with the test run, even one stopped with Ctrl+C.
process_guard.install()
