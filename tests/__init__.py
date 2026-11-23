"""Test package."""
import os

from ecommerce_callcenter_agent import process_guard

# Unit tests never call the intent classifier over the network: an empty key is kept by
# every load_dotenv(override=False), and perception.intent reads it as "not configured".
# Tests of the reader itself patch it.
os.environ["TYPESAFE_API_KEY"] = ""

# What the customer meant is read, in tests, by a deterministic offline reader built on the
# word rules the tests were written against (production never registers one).
from ecommerce_callcenter_agent.perception.intent import set_offline_reader  # noqa: E402
from tests.intent_fixture import read as _offline_read  # noqa: E402

set_offline_reader(_offline_read)

# Servers and helpers a test starts die with the test run, even one stopped with Ctrl+C.
process_guard.install()
