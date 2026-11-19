"""The offline audio flow and the chat flow stay independent (design 18.6).

Static checks over imports: nothing in ``audio/`` may reach into the chat extractor, the agent or memory, and
nothing outside ``audio/``, ``api/``, ``scripts/`` and ``tests/`` may use the audio flow's own extractor.
"""
import ast
import unittest
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1] / "src" / "ecommerce_callcenter_agent"
PREFIX = "ecommerce_callcenter_agent."

#: Modules the audio flow must never import.
FORBIDDEN_FROM_AUDIO = (
    "perception.extract", "perception.pipeline", "perception.perceive", "prompts.perception",
    "agent.nodes", "agent.runtime", "agent.memory", "memory",
)
#: Modules only the audio flow, the API and scripts/tests may import.
AUDIO_PRIVATE = ("audio.extract", "audio.recording", "audio.prompts")


def imported_modules(path: Path) -> set[str]:
    """Absolute module names a file imports, relative to the package (``audio.extract``)."""
    names = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            candidates = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            candidates = [node.module] + [f"{node.module}.{alias.name}" for alias in node.names]
        else:
            continue
        names.update(name[len(PREFIX):] for name in candidates if name.startswith(PREFIX))
    return names


def is_under(module: str, prefix: str) -> bool:
    return module == prefix or module.startswith(prefix + ".")


def forbidden_for_audio(modules) -> list[str]:
    return sorted(m for m in modules if any(is_under(m, f) for f in FORBIDDEN_FROM_AUDIO))


class AudioBoundaryTests(unittest.TestCase):
    def test_audio_does_not_import_the_chat_extractor_agent_or_memory(self):
        violations = []
        for path in sorted((PACKAGE / "audio").glob("*.py")):
            violations += [f"{path.name} imports {module}"
                           for module in forbidden_for_audio(imported_modules(path))]
        self.assertEqual(violations, [])

    def test_only_audio_and_api_use_the_audio_private_modules(self):
        violations = []
        for path in sorted(PACKAGE.rglob("*.py")):
            relative = path.relative_to(PACKAGE).parts
            if relative[0] in {"audio", "api"}:
                continue
            for module in imported_modules(path):
                if any(is_under(module, private) for private in AUDIO_PRIVATE):
                    violations.append(f"{'/'.join(relative)} imports {module}")
        self.assertEqual(violations, [])

    def test_chat_modules_no_longer_hold_recording_code(self):
        prompts = (PACKAGE / "prompts" / "perception.py").read_text(encoding="utf-8")
        self.assertNotIn("RECORDING_PERCEPTION_PROMPT", prompts)
        extract = (PACKAGE / "perception" / "extract.py").read_text(encoding="utf-8")
        self.assertNotIn("extract_recording_batch", extract)
        pipeline = (PACKAGE / "perception" / "pipeline.py").read_text(encoding="utf-8")
        for name in ("RecordingTurn", "PreparedRecording", "prepare_recording"):
            self.assertNotIn(name, pipeline)
        self.assertFalse((PACKAGE / "perception" / "entities.py").exists())

    def test_the_boundary_check_itself_detects_violations(self):
        # Guards the guard: these imports must be reported, an allowed one must not.
        self.assertEqual(
            forbidden_for_audio({"perception.extract", "agent.nodes.tool", "memory.engine",
                                 "perception.numbers", "guardrails.pii", "audio.extract"}),
            ["agent.nodes.tool", "memory.engine", "perception.extract"])


if __name__ == "__main__":
    unittest.main()
