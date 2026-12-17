#!/usr/bin/env python3
"""Run a brace-syntax ``.by`` script as ``__main__``.

Usage:
    python3 run.py [script.by] [script args...]

With no script, runs ``samples/app.by``.
"""

from __future__ import annotations

import io
import os
import sys
import tokenize

PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from brace_import import translate  # noqa: E402


def run_script(path: str, script_args: list[str] | None = None) -> None:
    full_path = os.path.abspath(path)
    with open(full_path, "rb") as f:
        data = f.read()
    encoding, _ = tokenize.detect_encoding(io.BytesIO(data).readline)
    source = data.decode(encoding)
    code = compile(translate(source), full_path, "exec")

    old_argv = sys.argv[:]
    sys.argv = [full_path] + list(script_args or [])
    namespace = {
        "__name__": "__main__",
        "__file__": full_path,
        "__package__": None,
        "__cached__": None,
        "__spec__": None,
        "__builtins__": __builtins__,
        "__doc__": None,
    }
    try:
        exec(code, namespace)
    finally:
        sys.argv = old_argv


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] in ("-h", "--help"):
        print((__doc__ or "").strip())
        return 0

    if args:
        script = args[0]
        script_args = args[1:]
        if not os.path.isabs(script) and not os.path.exists(script):
            candidate = os.path.join(PROJECT_ROOT, script)
            if os.path.exists(candidate):
                script = candidate
    else:
        script = os.path.join(PROJECT_ROOT, "samples", "app.by")
        script_args = []

    if not os.path.exists(script):
        print(f"run.py: script not found: {script}", file=sys.stderr)
        return 2

    run_script(script, script_args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
