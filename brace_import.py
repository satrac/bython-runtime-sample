"""Runtime import hook for brace-syntax Python modules (``*.by``).

Importing this module installs a meta-path finder that loads ``.by`` modules,
translates their brace suites into indentation-based Python, and compiles the
result in memory.  Translation is line-preserving so tracebacks point at the
original ``.by`` file and line number.

Example:
    import brace_import          # installs the hook
    import samples.hello         # loads samples/hello.by

Suite style:
    def greet(name) {
        if name {
            return f"hello {name}"
        } else {
            return "hello"
        }
    }

Suite-opening braces may be K&R style (at the end of the header line) or Allman
style (on their own line immediately after the header, ignoring blank/comment
lines). Both styles may be mixed in the same file. Closing suite braces go at
the start of a line (``} else {`` is fine). Dict/set/tuple literals,
f-strings, comments, and multi-line strings are handled by the tokenizer.
One-line suites like ``if x { y() }`` are not supported.
"""

from __future__ import annotations

import importlib.abc
import importlib.util
import io
import os
import sys
import tokenize
from collections import defaultdict
from collections.abc import Sequence
from importlib.machinery import ModuleSpec
from types import CodeType, ModuleType
from typing import override

__all__ = ["translate", "install", "uninstall", "BraceFinder", "BraceLoader"]

EXTENSION = ".by"
PACKAGE_SUFFIX = "__init__" + EXTENSION

SUITE_KEYWORDS = frozenset(
    {
        "if",
        "elif",
        "else",
        "for",
        "while",
        "def",
        "class",
        "with",
        "try",
        "except",
        "finally",
        "match",
        "case",
        "async",
    }
)

# Keywords that cannot end an expression, so a following '{' is a literal.
_NON_EXPR_NAMES = frozenset(
    {
        "and",
        "or",
        "not",
        "in",
        "is",
        "lambda",
        "if",
        "for",
        "await",
        "yield",
        "from",
        "import",
        "as",
        "with",
        "assert",
        "del",
        "raise",
        "global",
        "nonlocal",
        "return",
        "while",
        "def",
        "class",
        "elif",
        "case",
        "match",
        "async",
    }
)

_IGNORED_TOKEN_TYPES = frozenset(
    {
        tokenize.NL,
        tokenize.NEWLINE,
        tokenize.INDENT,
        tokenize.DEDENT,
        tokenize.COMMENT,
        tokenize.ENDMARKER,
        getattr(tokenize, "ENCODING", tokenize.ENDMARKER),
    }
)

_FSTRING_START = getattr(tokenize, "FSTRING_START", None)
_FSTRING_END = getattr(tokenize, "FSTRING_END", None)


def _can_precede_suite_brace(tok: tokenize.TokenInfo | None) -> bool:
    if tok is None:
        return False
    if tok.type == tokenize.NAME:
        return tok.string not in _NON_EXPR_NAMES
    if tok.type in (tokenize.NUMBER, tokenize.STRING):
        return True
    if _FSTRING_END is not None and tok.type == _FSTRING_END:
        return True
    return tok.type == tokenize.OP and tok.string in (")", "]", "}")


def _split_newline(raw: str) -> tuple[str, str]:
    if raw.endswith("\r\n"):
        return raw[:-2], "\r\n"
    if raw.endswith(("\n", "\r")):
        return raw[:-1], raw[-1]
    return raw, ""


def _note_statement_start(
    tok: tokenize.TokenInfo,
    at_stmt_start: bool,
    clause_keyword: str | None,
    expr_stack: list[str],
) -> tuple[bool, str | None]:
    if at_stmt_start and not expr_stack:
        if tok.type == tokenize.NAME and tok.string in SUITE_KEYWORDS:
            clause_keyword = tok.string
        at_stmt_start = False
    return at_stmt_start, clause_keyword


def _apply_edits(
    content: str,
    opens: list[int],
    closes: list[int],
    colons: Sequence[int] = (),
) -> str:
    removes = set(closes)
    adds = set(opens)
    inserts = set(colons)
    parts: list[str] = []
    for col, ch in enumerate(content):
        if col in inserts:
            parts.append(":")
        if col in removes:
            continue
        if col in adds:
            while parts and parts[-1] in " \t":
                _ = parts.pop()
            parts.append(":")
        else:
            parts.append(ch)
    if len(content) in inserts:
        parts.append(":")
    return "".join(parts)


def translate(source: str) -> str:
    """Translate brace-suite Python source into ordinary Python source.

    Raises SyntaxError/TokenError if the input cannot be tokenized (for
    example, unbalanced braces).
    """
    lines = source.splitlines(keepends=True)
    tokens = list(tokenize.generate_tokens(io.StringIO(source).readline))

    row_tokens: dict[int, list[tokenize.TokenInfo]] = defaultdict(list)
    protected_rows: set[int] = set()
    for tok in tokens:
        if tok.type in _IGNORED_TOKEN_TYPES:
            continue
        if tok.start[0] <= len(lines):
            row_tokens[tok.start[0]].append(tok)
        if tok.end[0] > tok.start[0]:
            for row in range(tok.start[0] + 1, min(tok.end[0], len(lines)) + 1):
                protected_rows.add(row)

    opens: dict[int, list[int]] = defaultdict(list)
    closes: dict[int, list[int]] = defaultdict(list)
    allman_opens: dict[int, list[int]] = defaultdict(list)
    colon_inserts: dict[int, list[int]] = defaultdict(list)

    expr_stack: list[str] = []
    fstring_depth = 0
    clause_keyword: str | None = None
    at_stmt_start = True
    prev_sig: tokenize.TokenInfo | None = None
    prev_backslash = False
    pending_allman: tuple[int, int] | None = None  # (header row, colon column)

    for row, raw in enumerate(lines, start=1):
        content, _ = _split_newline(raw)
        toks = row_tokens.get(row, [])

        # Blank/comment lines between an Allman header and its opening brace
        # do not cancel the pending header.
        if pending_allman is not None and not toks and row not in protected_rows:
            continue

        # A standalone '{' after a complete suite header is Allman style: put
        # the header's ':' on the header row and remove this brace row's '{'.
        if (
            pending_allman is not None
            and not expr_stack
            and fstring_depth == 0
            and row not in protected_rows
            and len(toks) == 1
            and toks[0].type == tokenize.OP
            and toks[0].string == "{"
        ):
            header_row, colon_col = pending_allman
            colon_inserts[header_row].append(colon_col)
            allman_opens[row].append(toks[0].start[1])
            pending_allman = None
            clause_keyword = None
            at_stmt_start = False
            prev_sig = toks[0]
            prev_backslash = False
            continue

        # Allman header followed by an inline body: `if x` then `{ y() }`.
        if (
            pending_allman is not None
            and not expr_stack
            and fstring_depth == 0
            and row not in protected_rows
            and toks
            and toks[0].type == tokenize.OP
            and toks[0].string == "{"
        ):
            raise SyntaxError(
                f"line {row}: one-line brace suites are not supported; use ':' for a one-line suite or put '{{' at the end of the header / on its own line"
            )

        # If the pending header was not followed by a standalone '{', it was
        # not an Allman suite after all; process this row normally.
        pending_allman = None

        continues = (
            bool(expr_stack)
            or fstring_depth > 0
            or row in protected_rows
            or prev_backslash
        )
        if not continues:
            clause_keyword = None
            at_stmt_start = True
        prev_backslash = False
        row_suite_colon = False

        for idx, tok in enumerate(toks):
            is_last = idx == len(toks) - 1

            if _FSTRING_START is not None and tok.type == _FSTRING_START:
                fstring_depth += 1
                at_stmt_start, clause_keyword = _note_statement_start(
                    tok, at_stmt_start, clause_keyword, expr_stack
                )
                prev_sig = tok
                continue

            if _FSTRING_END is not None and tok.type == _FSTRING_END:
                fstring_depth -= 1
                prev_sig = tok
                continue

            if fstring_depth > 0:
                # Braces and brackets inside an f-string expression are not
                # brace-suite delimiters.
                continue

            if tok.type == tokenize.OP and tok.string == ":":
                if not expr_stack and clause_keyword is not None:
                    row_suite_colon = True
                at_stmt_start, clause_keyword = _note_statement_start(
                    tok, at_stmt_start, clause_keyword, expr_stack
                )
                prev_sig = tok
                continue

            if tok.type == tokenize.OP and tok.string == "{":
                if (
                    not expr_stack
                    and clause_keyword is not None
                    and _can_precede_suite_brace(prev_sig)
                ):
                    if not is_last:
                        raise SyntaxError(
                            f"line {row}: one-line brace suites are not supported; use ':' for a one-line suite or put '{{' at the end of the header / on its own line"
                        )
                    opens[row].append(tok.start[1])
                    clause_keyword = None
                    at_stmt_start = False
                    prev_sig = tok
                    continue
                at_stmt_start, clause_keyword = _note_statement_start(
                    tok, at_stmt_start, clause_keyword, expr_stack
                )
                expr_stack.append("{")
                prev_sig = tok
                continue

            if tok.type == tokenize.OP and tok.string == "}":
                if expr_stack and expr_stack[-1] == "{":
                    _ = expr_stack.pop()
                    prev_sig = tok
                    continue
                if expr_stack:
                    raise SyntaxError(
                        f"mismatched '}}' on line {row} (expected {expr_stack[-1]} to close)"
                    )
                closes[row].append(tok.start[1])
                clause_keyword = None
                at_stmt_start = True
                prev_sig = tok
                continue

            if tok.type == tokenize.OP and tok.string in "([":
                at_stmt_start, clause_keyword = _note_statement_start(
                    tok, at_stmt_start, clause_keyword, expr_stack
                )
                expr_stack.append(tok.string)
                prev_sig = tok
                continue

            if tok.type == tokenize.OP and tok.string in ")]":
                if expr_stack and (
                    (tok.string == ")" and expr_stack[-1] == "(")
                    or (tok.string == "]" and expr_stack[-1] == "[")
                ):
                    _ = expr_stack.pop()
                prev_sig = tok
                continue

            at_stmt_start, clause_keyword = _note_statement_start(
                tok, at_stmt_start, clause_keyword, expr_stack
            )
            prev_sig = tok

        if row not in protected_rows and fstring_depth == 0:
            prev_backslash = content.rstrip().endswith("\\")

        # A suite header that did not open with '{' may be Allman style; wait
        # to see whether the next code line is a standalone '{'.
        if (
            clause_keyword is not None
            and not row_suite_colon
            and not expr_stack
            and fstring_depth == 0
            and not prev_backslash
            and prev_sig is not None
            and prev_sig.end[0] == row
            and not (prev_sig.type == tokenize.OP and prev_sig.string == ":")
        ):
            pending_allman = (row, prev_sig.end[1])

    depth = 0
    out_lines: list[str] = []
    for row, raw in enumerate(lines, start=1):
        content, newline = _split_newline(raw)
        row_opens = opens.get(row, [])
        row_closes = closes.get(row, [])
        row_allman = allman_opens.get(row, [])
        row_colons = colon_inserts.get(row, [])

        if row_opens or row_closes or row_allman or row_colons:
            edited = _apply_edits(
                content,
                row_opens,
                row_closes + row_allman,
                row_colons,
            )
        else:
            edited = content

        line_depth = max(depth - len(row_closes), 0)

        if row in protected_rows:
            out_lines.append(edited + newline)
        elif not edited.strip():
            out_lines.append(newline)
        else:
            out_lines.append("    " * line_depth + edited.lstrip() + newline)

        depth = line_depth + len(row_opens) + len(row_allman)

    return "".join(out_lines)


class BraceLoader(importlib.abc.SourceLoader):
    """SourceLoader that translates brace suites before compiling."""

    path: str
    _is_pkg: bool

    def __init__(self, path: str, is_pkg: bool = False) -> None:
        self.path = path
        self._is_pkg = is_pkg

    @override
    def get_filename(self, fullname: str) -> str:
        return self.path

    @override
    def is_package(self, fullname: str) -> bool:
        return self._is_pkg

    @override
    def get_data(self, path: str) -> bytes:
        with open(path, "rb") as f:
            return f.read()

    @override
    def source_to_code(
        self,
        data: object,
        path: str | bytes | os.PathLike[str],
        *,
        _optimize: int = -1,
    ) -> CodeType:
        if isinstance(data, str):
            raw = data.encode("utf-8")
        elif isinstance(data, bytes):
            raw = data
        elif isinstance(data, bytearray):
            raw = bytes(data)
        elif isinstance(data, memoryview):
            raw = data.tobytes()
        else:
            raise TypeError(f"unsupported source data type: {type(data).__name__}")
        encoding, _ = tokenize.detect_encoding(io.BytesIO(raw).readline)
        source = raw.decode(encoding)
        translated = translate(source)
        return compile(
            translated,
            os.fsdecode(path),
            "exec",
            dont_inherit=True,
            optimize=_optimize,
        )


class BraceFinder(importlib.abc.MetaPathFinder):
    """MetaPathFinder that locates ``module.by`` and ``package/__init__.by``."""

    @override
    def find_spec(
        self,
        fullname: str,
        path: Sequence[str] | None = None,
        target: ModuleType | None = None,
    ) -> ModuleSpec | None:
        tail = fullname.rsplit(".", 1)[-1]
        search_path: Sequence[str] = sys.path if path is None else path
        for entry in search_path:
            root = os.fspath(entry) if entry else os.getcwd()
            pkg = os.path.join(root, tail, PACKAGE_SUFFIX)
            if os.path.isfile(pkg):
                return importlib.util.spec_from_file_location(
                    fullname,
                    pkg,
                    loader=BraceLoader(pkg, True),
                    submodule_search_locations=[os.path.dirname(pkg)],
                )
            mod = os.path.join(root, tail + EXTENSION)
            if os.path.isfile(mod):
                return importlib.util.spec_from_file_location(
                    fullname,
                    mod,
                    loader=BraceLoader(mod),
                )
        return None


_FINDER = BraceFinder()


def install() -> None:
    """Install the import hook (idempotent)."""
    if _FINDER not in sys.meta_path:
        sys.meta_path.insert(0, _FINDER)


def uninstall() -> None:
    """Remove the import hook if installed."""
    if _FINDER in sys.meta_path:
        sys.meta_path.remove(_FINDER)


install()
