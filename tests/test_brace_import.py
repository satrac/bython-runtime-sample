"""Tests for the brace import hook and sample modules."""

from __future__ import annotations

import importlib
import os
import subprocess
import sys
import traceback
import unittest
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import brace_import  # noqa: E402


def load_sample(name: str) -> Any:
    """Import a .by sample module at runtime without static-analysis imports."""
    return importlib.import_module(name)


class TranslateTests(unittest.TestCase):
    def test_line_count_and_basic_translation(self) -> None:
        source = (
            "def classify(value) {\n"
            "    if value < 0 {\n"
            '        return "negative"\n'
            "    } elif value == 0 {\n"
            '        return "zero"\n'
            "    } else {\n"
            '        return "positive"\n'
            "    }\n"
            "}\n"
        )
        translated = brace_import.translate(source)
        self.assertEqual(
            len(source.splitlines()),
            len(translated.splitlines()),
        )
        namespace: dict = {}
        exec(compile(translated, "classify.by", "exec"), namespace)
        classify = namespace["classify"]
        self.assertEqual(classify(-1), "negative")
        self.assertEqual(classify(0), "zero")
        self.assertEqual(classify(1), "positive")
        compile(translated, "classify.by", "exec")

    def test_literals_comments_and_strings(self) -> None:
        source = '''def demo() {
    tags = {"alpha", "beta"}
    config = {
        "name": "bracepy",
        "word": "{ not a suite }",
        "items": [1, 2, 3],
    }
    if config == {"name": "bracepy", "word": "{ not a suite }", "items": [1, 2, 3]} or False {
        # A comment with braces { } should be ignored.
        banner = """
multiline {
    braces and indentation }
"""
        return {
            "tags": sorted(tags),
            "word": config["word"],
            "banner_has_braces": "{" in banner and "}" in banner,
        }
    } else {
        return {}
    }
}
'''
        translated = brace_import.translate(source)
        self.assertEqual(len(source.splitlines()), len(translated.splitlines()))
        namespace: dict = {}
        exec(compile(translated, "demo.by", "exec"), namespace)
        result = namespace["demo"]()
        self.assertEqual(result["tags"], ["alpha", "beta"])
        self.assertEqual(result["word"], "{ not a suite }")
        self.assertTrue(result["banner_has_braces"])
        compile(translated, "demo.by", "exec")

    def test_multiline_header_and_backslash_continuation(self) -> None:
        source = """def multi(a, b) {
    if (
        a == {"x": 1}
        and b
    ) {
        return "yes"
    }
    if a and \\
       b {
        return "also yes"
    }
    return "no"
}
"""
        translated = brace_import.translate(source)
        namespace: dict = {}
        exec(compile(translated, "multi.by", "exec"), namespace)
        multi = namespace["multi"]
        self.assertEqual(multi({"x": 1}, True), "yes")
        self.assertEqual(multi(True, True), "also yes")
        self.assertEqual(multi({}, True), "no")

    def test_allman_and_mixed_styles(self) -> None:
        source = """def allman(x)
{
    if x
    {
        return "yes"
    }
    else
    {
        return "no"
    }
}

def mixed(x) {
    if x < 0
    {
        return "negative"
    } elif x == 0 {
        return "zero"
    }
    # comment between header and brace
    else
    {
        return "positive"
    }
}

def multiline(a, b)
{
    if (
        a > 0
        and b > 0
    )
    {
        return "both"
    } else {
        return "other"
    }
}
"""
        translated = brace_import.translate(source)
        self.assertEqual(len(source.splitlines()), len(translated.splitlines()))
        namespace: dict = {}
        exec(compile(translated, "allman.by", "exec"), namespace)
        self.assertEqual(namespace["allman"](True), "yes")
        self.assertEqual(namespace["allman"](False), "no")
        mixed = namespace["mixed"]
        self.assertEqual(mixed(-1), "negative")
        self.assertEqual(mixed(0), "zero")
        self.assertEqual(mixed(1), "positive")
        multiline = namespace["multiline"]
        self.assertEqual(multiline(1, 2), "both")
        self.assertEqual(multiline(1, 0), "other")

    def test_one_line_brace_suite_raises_descriptive_error(self) -> None:
        samples = [
            ("if a == b { a += 1 }\n", "line 1"),
            ("def add(a, b) { return a + b }\n", "line 1"),
            ('if cfg == {"a": 1} { run() }\n', "line 1"),
            ("if a == b\n{ a += 1 }\n", "line 2"),
        ]
        for source, expected_line in samples:
            with self.subTest(source=source):
                with self.assertRaises(SyntaxError) as caught:
                    brace_import.translate(source)
                message = str(caught.exception)
                self.assertIn("one-line brace suites are not supported", message)
                self.assertIn(expected_line, message)
                self.assertIn("use ':'", message)

    def test_python_colon_one_liners_pass_through(self) -> None:
        source = (
            "def choose(a, b) {\n"
            "    if a == b: return 1\n"
            "    else: return 0\n"
            "}\n"
            "def double(x): return x * 2\n"
            "def config(x): return {\"ok\": x}\n"
            "if double(2) == 4: value = 'ok'\n"
            "else: value = 'bad'\n"
        )
        translated = brace_import.translate(source)
        self.assertEqual(len(source.splitlines()), len(translated.splitlines()))
        namespace: dict = {}
        exec(compile(translated, "colon.by", "exec"), namespace)
        self.assertEqual(namespace["choose"](1, 1), 1)
        self.assertEqual(namespace["choose"](1, 2), 0)
        self.assertEqual(namespace["double"](3), 6)
        self.assertEqual(namespace["config"](7), {"ok": 7})
        self.assertEqual(namespace["value"], "ok")

    def test_traceback_uses_original_filename_and_line(self) -> None:
        source = """def explode() {
    data = {"ok": True}
    if data["ok"] {
        raise ValueError("boom")
    }
}
"""
        translated = brace_import.translate(source)
        namespace: dict = {}
        exec(compile(translated, "boom.by", "exec"), namespace)
        try:
            namespace["explode"]()
        except ValueError as exc:
            frames = traceback.extract_tb(exc.__traceback__)
        else:
            self.fail("explode() did not raise ValueError")
        last = frames[-1]
        self.assertEqual(last.filename, "boom.by")
        self.assertEqual(last.lineno, 4)


class SampleImportTests(unittest.TestCase):
    def test_package_samples_load_from_by_files(self) -> None:
        hello = load_sample("samples.hello")
        literals = load_sample("samples.literals")
        shapes = load_sample("samples.shapes")

        self.assertTrue(hello.__file__.endswith("samples/hello.by"))
        self.assertTrue(shapes.__file__.endswith("samples/shapes/__init__.by"))
        self.assertTrue(shapes.geometry.__file__.endswith("samples/shapes/geometry.by"))

        self.assertEqual(hello.greet("runtime"), "hello, runtime!")
        self.assertEqual(hello.countdown(3), [3, 2, 1])
        self.assertEqual(
            [hello.triage(n) for n in (-1, 0, 1)],
            ["negative", "zero", "positive"],
        )

        defaults = shapes.build_defaults()
        self.assertEqual(
            [type(shape).__name__ for shape in defaults],
            ["Circle", "Rectangle"],
        )
        self.assertEqual(
            sorted(shapes.describe(defaults)),
            ["circle", "rectangle"],
        )

        result = literals.demo()
        self.assertEqual(result["tags"], ["alpha", "beta"])
        self.assertIn("not a suite", result["message"])
        self.assertTrue(result["banner_has_braces"])

    def test_allman_mixed_sample_loads(self) -> None:
        allman_mixed = load_sample("samples.allman_mixed")
        allman_style = allman_mixed.allman_style
        kr_style = allman_mixed.kr_style
        mixed_style = allman_mixed.mixed_style
        multiline_header = allman_mixed.multiline_header

        self.assertEqual(
            [allman_style(n) for n in (-1, 0, 1)],
            ["negative", "zero", "positive"],
        )
        self.assertEqual(mixed_style([-2, 3]), ["negative", "non-negative"])
        self.assertEqual(kr_style(1), "truthy")
        self.assertEqual(kr_style(0), "falsy")
        self.assertEqual(multiline_header(1, 1), "both positive")
        self.assertEqual(multiline_header(1, 0), "other")

    def test_by_module_imports_plain_py_module(self) -> None:
        geometry = load_sample("samples.shapes.geometry")
        plain_geometry = load_sample("samples.shapes.plain_geometry")

        self.assertTrue(plain_geometry.__file__.endswith("samples/shapes/plain_geometry.py"))
        self.assertEqual(geometry.Rectangle(3.0, 4.0).diagonal(), 5.0)

    def test_python_script_imports_by_geometry(self) -> None:
        python_client = load_sample("python_client")
        report = python_client.build_report()
        self.assertTrue(report["geometry_file"].endswith("samples/shapes/geometry.by"))
        self.assertEqual(report["diagonal"], 5.0)

        proc = subprocess.run(
            [sys.executable, str(PROJECT_ROOT / "python_client.py")],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("samples/shapes/geometry.by", proc.stdout)
        self.assertIn("3x4 rectangle diagonal: 5.0", proc.stdout)

    def test_runner_executes_sample_app(self) -> None:
        proc = subprocess.run(
            [sys.executable, str(PROJECT_ROOT / "run.py")],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("hello, Bython runtime!", proc.stdout)
        self.assertIn("countdown: [3, 2, 1]", proc.stdout)
        self.assertIn("allman: ['negative', 'zero', 'positive']", proc.stdout)
        self.assertIn("mixed: ['negative', 'non-negative']", proc.stdout)
        self.assertIn("areas by type:", proc.stdout)
        self.assertIn("3x4 rectangle diagonal: 5.0", proc.stdout)
        self.assertIn("banner contains braces: True", proc.stdout)

    def test_runner_traceback_points_at_by_line(self) -> None:
        proc = subprocess.run(
            [sys.executable, str(PROJECT_ROOT / "run.py"), "samples/error_demo.by"],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 1)
        self.assertIn('samples/error_demo.by", line 7, in explode', proc.stderr)
        self.assertIn("traceback should point at this line", proc.stderr)

    def test_sitecustomize_auto_installs_hook(self) -> None:
        env = os.environ.copy()
        existing = env.get("PYTHONPATH")
        env["PYTHONPATH"] = (
            str(PROJECT_ROOT)
            if not existing
            else os.pathsep.join([str(PROJECT_ROOT), existing])
        )
        code = (
            "import samples.hello as h; "
            "import samples.shapes as s; "
            "print(h.greet('sitecustomize')); "
            "print(sorted(s.describe(s.build_defaults())))"
        )
        proc = subprocess.run(
            [sys.executable, "-c", code],
            cwd=PROJECT_ROOT,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("hello, sitecustomize!", proc.stdout)
        self.assertIn("['circle', 'rectangle']", proc.stdout)


if __name__ == "__main__":
    unittest.main()
