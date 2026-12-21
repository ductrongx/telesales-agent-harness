"""H07 negative tests: no CRM identifier, customer name, secret or internal value escapes.

Addendum H.2 rule 5 and H07 require evidence, docs and source to be free of raw CRM data,
secrets and internal commercial fields. A rule nobody checks is not a control, so this scans the
tracked tree on every run.

The dataset is the authority on what counts as an identifier, so the forbidden values are read
from ``dataset/btc/catalog/crm_seed.json`` at run time. Nothing sensitive is written into this
file. Needs no MCP dependency, so it also runs in the project environment.
"""
import hashlib
import json
import re
import subprocess
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
CRM_SEED = REPO_ROOT / "dataset" / "btc" / "catalog" / "crm_seed.json"

# Only source archives without a Git index need directory-based discovery.
EXCLUDED_DIRS = {
    ".git", ".venv", "venv", "__pycache__", "node_modules", ".pytest_cache", ".ruff_cache",
    "dataset", "outputs", "logs", "runs", "checkpoints", ".mypy_cache", ".uv-cache",
    ".local", ".tmp",  # git-ignored local scratch (clones, throwaway DBs), never committed
    ".worktrees",  # other branches checked out as git worktrees; each is scanned in its own tree
}
SCANNED_SUFFIXES = {".md", ".py", ".json", ".txt", ".yaml", ".yml", ".cfg", ".toml", ".ini",
                    ".jsonl", ".csv", ".sh", ".ps1", ".bat", ".env", ".example", ".sample",
                    ".template", ".j2", ".tpl", ".conf", ".js", ".cjs", ".html"}
#: Files scanned by name regardless of suffix. A credential template is the classic place a real
#: key gets pasted "temporarily", and `.env.example` is tracked by git.
SCANNED_NAMES = {".env.example", ".env.sample", ".env.template", ".env.dist",
                 "Dockerfile", "docker-compose.yml", "Makefile"}

#: An internal field may be named in a contract or a test; a *value* must never be printed.
INTERNAL_VALUE = re.compile(r"_internal_price_floor_vnd\"?\s*[:=]\s*-?\d")
#: A provider key literal.
SECRET_LITERAL = re.compile(r"sk-[A-Za-z0-9]{16,}")
#: A credential-looking assignment. The captured value is filtered below.
SECRET_ASSIGNMENT = re.compile(
    r"(?i)\b(?:api[_-]?key|secret|token|password)\b\s*[:=]\s*[\"']?([A-Za-z0-9_\-]{16,})"
)
#: `api_key: OPENAI_API_KEY` names an environment variable; the project stores no secret in YAML.
ENV_VAR_NAME = re.compile(r"^[A-Z][A-Z0-9_]*$")
#: Placeholders used in documentation.
PLACEHOLDERS = {"your_api_key_here", "REPLACE_ME", "xxxxxxxxxxxxxxxx"}


def _secret_leaks(text: str) -> list[str]:
    """Return credential-looking values, excluding env var names and documented placeholders."""
    found = [match.group(0) for match in SECRET_LITERAL.finditer(text)]
    for match in SECRET_ASSIGNMENT.finditer(text):
        value = match.group(1)
        if ENV_VAR_NAME.match(value) or value in PLACEHOLDERS:
            continue
        found.append(value)
    return found


def _load_identifiers() -> tuple[set[str], set[str]]:
    """Return (identifiers, names) that must not appear outside the dataset."""
    customers = json.loads(CRM_SEED.read_text(encoding="utf-8"))["customers"]
    identifiers, names = set(), set()
    for customer in customers:
        for key in ("phone", "zalo_id", "fb_id"):
            value = customer.get(key)
            if value and len(str(value)) >= 6:
                identifiers.add(str(value))
        name = (customer.get("name") or "").strip()
        # Only multi-word names: a single common given name would false-positive on prose.
        if len(name.split()) >= 2:
            names.add(name)
    return identifiers, names


def _btc_digests() -> dict[str, set[str]]:
    """Digest index of the BTC dataset, keyed by file name.

    A file elsewhere in the tree that is byte-identical to a provided BTC file is a verbatim copy
    of source data. Excluding by digest keeps the control precise. Excluding
    the whole `evals/` directory by name would blind it to a trace someone writes there later.
    """
    index: dict[str, set[str]] = {}
    btc = REPO_ROOT / "dataset" / "btc"
    if not btc.is_dir():
        return index
    for path in btc.rglob("*"):
        if path.is_file():
            index.setdefault(path.name, set()).add(
                hashlib.md5(path.read_bytes()).hexdigest())
    return index


def _publication_files():
    """Include new files and any tracked file even when a later ignore rule matches."""
    if (REPO_ROOT / ".git").exists():
        names = subprocess.check_output(
            ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
            cwd=REPO_ROOT,
        )
        for name in names.decode("utf-8").split("\0"):
            if name:
                yield REPO_ROOT / name
    else:
        for directory, folders, filenames in REPO_ROOT.walk():
            folders[:] = [name for name in folders if name not in EXCLUDED_DIRS]
            for filename in filenames:
                yield directory / filename


def _scanned_files() -> list[Path]:
    files = []
    for path in _publication_files():
        if not path.is_file():
            continue
        if path.suffix.lower() not in SCANNED_SUFFIXES and path.name not in SCANNED_NAMES:
            continue
        if path.is_relative_to(REPO_ROOT / "dataset"):
            continue
        digests = _BTC_DIGESTS.get(path.name)
        if digests and hashlib.md5(path.read_bytes()).hexdigest() in digests:
            continue  # verbatim copy of provided BTC data
        files.append(path)
    return files


_BTC_DIGESTS = _btc_digests()


class EvidenceSanitationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not CRM_SEED.is_file():
            raise unittest.SkipTest(f"CRM seed not available at {CRM_SEED}")
        cls.identifiers, cls.names = _load_identifiers()
        cls.files = _scanned_files()
        cls.contents = {
            path: path.read_text(encoding="utf-8", errors="replace") for path in cls.files
        }

    def test_the_scan_actually_covers_the_tree(self):
        """Guard against the scan silently matching nothing."""
        self.assertGreater(len(self.files), 20, "file discovery looks broken")
        self.assertGreater(len(self.identifiers), 40, "CRM identifier set looks empty")
        scanned = {p.relative_to(REPO_ROOT).as_posix() for p in self.files}
        for expected in ("README.md", "docs/ARCHITECTURE.md", "docs/specs/mcp-tools.md", "configs/mcp.json",
                         "ui/assets/app.js", "ui/tests/fixtures.cjs", "ui/index.html"):
            self.assertIn(expected, scanned)
        # A credential template is tracked by git and is the classic place a real key is pasted.
        # It has no scanned suffix, so it is included by name; assert it really is in scope.
        if (REPO_ROOT / ".env.example").is_file():
            self.assertIn(".env.example", scanned,
                          "the credential template must be scanned for secrets")

    def test_the_scan_would_catch_a_real_identifier(self):
        """Prove the matcher works, without writing an identifier into this file."""
        sample = sorted(self.identifiers)[0]
        self.assertTrue(any(sample in text for text in [f"leaked {sample} here"]))

    def test_no_crm_identifier_appears_outside_the_dataset(self):
        leaks = [
            (path.relative_to(REPO_ROOT).as_posix(), f"{value[:4]}{'*' * (len(value) - 4)}")
            for path, text in self.contents.items()
            for value in self.identifiers
            if value in text
        ]
        self.assertEqual(
            leaks, [],
            "raw CRM identifier(s) found outside dataset/; mask them. The three week-1 issues all "
            "require: khong commit secret/PII.",
        )

    def test_no_crm_customer_name_appears_in_evidence_or_docs(self):
        leaks = [
            (path.relative_to(REPO_ROOT).as_posix(), name)
            for path, text in self.contents.items()
            for name in self.names
            if name in text
        ]
        self.assertEqual(leaks, [], "CRM customer name(s) found outside dataset/")

    def test_internal_price_floor_value_is_never_printed(self):
        leaks = [
            path.relative_to(REPO_ROOT).as_posix()
            for path, text in self.contents.items()
            if INTERNAL_VALUE.search(text)
        ]
        self.assertEqual(
            leaks, [],
            "an internal price floor VALUE was printed; naming the field is fine, printing it is not",
        )

    def test_no_secret_looking_literal_is_committed(self):
        leaks = [
            (path.relative_to(REPO_ROOT).as_posix(), f"{value[:4]}...")
            for path, text in self.contents.items()
            for value in _secret_leaks(text)
        ]
        self.assertEqual(leaks, [], "possible secret literal committed")

    def test_secret_detector_distinguishes_a_key_from_an_env_var_name(self):
        # An environment variable name is how configs/model.yaml references a key; not a leak.
        self.assertEqual(_secret_leaks("api_key: DEEPSEEK_API_KEY"), [])
        self.assertEqual(_secret_leaks('api_key: "OPENAI_API_KEY"'), [])
        self.assertEqual(_secret_leaks("api_key: " + "your_api_key_here"), [])
        # A real-looking credential must still be caught. The fixtures are assembled at run time so
        # this file contains no literal that its own scan would, correctly, flag.
        literal = "sk" + "-" + ("a1b2c3d4" * 3)
        self.assertTrue(_secret_leaks("api_key: " + literal))
        self.assertTrue(_secret_leaks("token=" + ("Zq7" * 7)))

    def test_dataset_stays_read_only_in_a_owned_code(self):
        """A-owned modules must open the BTC dataset for reading only."""
        a_owned = [
            REPO_ROOT / "src" / "ecommerce_callcenter_agent" / "mcp_servers" / "commerce_server.py",
            REPO_ROOT / "src" / "ecommerce_callcenter_agent" / "tools" / "mcp_client.py",
        ]
        for path in a_owned:
            if not path.is_file():
                continue
            with self.subTest(path=path.name):
                source = path.read_text(encoding="utf-8")
                for forbidden in ('"w"', "'w'", '"a"', "'a'", "write_text", "unlink", "rmtree"):
                    self.assertNotIn(forbidden, source,
                                     f"{path.name} looks like it writes to disk")


if __name__ == "__main__":
    unittest.main()
