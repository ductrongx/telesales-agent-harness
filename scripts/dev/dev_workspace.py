#!/usr/bin/env python
"""Run the Workspace API against an isolated dev store, so judge data is visible but apart.

    .\\.venv\\Scripts\\python.exe scripts/dev/dev_workspace.py
    .\\.venv\\Scripts\\python.exe scripts/dev/dev_workspace.py --port 8099 --improvement-db runs/llm-judge-development/improvement-judge.sqlite3

Why this exists. ``api/improvement.py`` serves the Bài học & Cải tiến page from
``settings.improvement_db``, which comes from ``API_IMPROVEMENT_DB`` (or ``C5_DB_PATH``).
Neither is set in ``.env``, so every ``/improvement/*`` route answers 503
``improvement_not_configured`` -- the page has nothing to show even though the store has
data. The fix is configuration, not code.

Why it does not edit ``.env``. ``Settings.from_env`` loads ``.env`` with
``override=False``, so a variable already in the process environment wins. This script sets
the variables for its own process only, which leaves the shared ``.env`` -- and whatever a
teammate is running from it -- untouched. Nothing here writes to the default store
``data/improvement.sqlite3``.

Chat and memory databases also point inside the dev directory, so a dev session cannot mix
conversations into whatever the team's configured databases hold.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))

DEV_ROOT = REPO_ROOT / "runs" / "llm-judge-development"
DEFAULT_IMPROVEMENT_DB = DEV_ROOT / "improvement-judge.sqlite3"
DEFAULT_WORKSPACE = DEV_ROOT / "workspace"


def dev_environment(*, improvement_db: Path, workspace: Path,
                    reviewer: str | None = None) -> dict[str, str]:
    """The variables an isolated dev Workspace needs, as a plain mapping."""
    workspace.mkdir(parents=True, exist_ok=True)
    env = {
        "API_IMPROVEMENT_DB": str(improvement_db),
        "API_CHAT_DB": str(workspace / "chat.sqlite3"),
        "API_MEMORY_DB": str(workspace / "memory"),
    }
    if reviewer:
        env["API_DEFAULT_REVIEWER"] = reviewer
    return env


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--improvement-db", type=Path, default=DEFAULT_IMPROVEMENT_DB)
    parser.add_argument("--workspace", type=Path, default=DEFAULT_WORKSPACE)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8099)
    parser.add_argument("--reviewer", help="API_DEFAULT_REVIEWER cho phiên dev")
    parser.add_argument("--print-env", action="store_true",
                        help="chỉ in các biến môi trường rồi thoát")
    args = parser.parse_args(argv)

    if not args.improvement_db.exists():
        print(f"{args.improvement_db} chưa tồn tại; chạy run_judge_eval.py "
              f"--publish-feedback trước", file=sys.stderr)
        return 2

    env = dev_environment(improvement_db=args.improvement_db, workspace=args.workspace,
                          reviewer=args.reviewer)
    if args.print_env:
        for key, value in env.items():
            print(f"{key}={value}")
        return 0

    os.environ.update(env)
    os.environ.setdefault("API_HOST", args.host)
    os.environ.setdefault("API_PORT", str(args.port))

    import uvicorn

    print(f"Workspace dev: http://{args.host}:{args.port}/workspace  "
          f"(store: {args.improvement_db})", file=sys.stderr)
    uvicorn.run("ecommerce_callcenter_agent.api.app:create_app", factory=True,
                host=args.host, port=args.port, workers=1, access_log=False, reload=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
