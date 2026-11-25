"""The voice config for tests: the real one, but never saving what a test call "heard" (``calls.capture_dir`` is a
debugging aid pointed at a folder of real recordings; test tones must not land in it)."""
import dataclasses

from ecommerce_callcenter_agent.voice.config import load_voice_config


def quiet_config():
    config = load_voice_config()
    return dataclasses.replace(config, calls=dataclasses.replace(config.calls, capture_dir=""))
