"""Stop every process this project left running: servers, MCP children, test helpers.

A process belongs to the project when its executable is the project's virtualenv or its
command line names the project folder. This shell and the processes that started it are
never touched.

    uv run python scripts/dev/cleanup.py            # stop them
    uv run python scripts/dev/cleanup.py --dry-run  # only list them
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path

import psutil

ROOT = Path(__file__).resolve().parents[2]


def _project_processes() -> list[psutil.Process]:
    root = os.path.normcase(str(ROOT))
    me = psutil.Process()
    spared = {me.pid, *(p.pid for p in me.parents())}
    found = []
    for proc in psutil.process_iter(["pid", "exe", "cmdline"]):
        if proc.pid in spared:
            continue
        exe = os.path.normcase(proc.info["exe"] or "")
        cmdline = os.path.normcase(" ".join(proc.info["cmdline"] or []))
        if exe.startswith(root) or root in cmdline:
            found.append(proc)
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true", help="list, do not stop")
    args = parser.parse_args()

    procs = _project_processes()
    if not procs:
        print("No project process is running.")
        return 0
    total = 0
    for proc in procs:
        try:
            rss = proc.memory_info().rss
            command = " ".join(proc.cmdline())[:140]
        except psutil.Error:
            continue
        total += rss
        print(f"{proc.pid:>7}  {rss / 2**20:>8.0f} MB  {command}")
    print(f"{len(procs)} process(es), {total / 2**20:.0f} MB")
    if args.dry_run:
        return 0

    for proc in procs:
        try:
            proc.terminate()
        except psutil.Error:
            pass
    _, alive = psutil.wait_procs(procs, timeout=5)
    for proc in alive:
        try:
            proc.kill()
        except psutil.Error:
            pass
    psutil.wait_procs(alive, timeout=5)
    print(f"Stopped. Freed about {total / 2**20:.0f} MB.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
