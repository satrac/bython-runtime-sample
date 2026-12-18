# bython-runtime-sample

A small sample project showing how to use brace-syntax Python (`.by` files, in
the style of Bython) without a build step, via a Python **import hook** in
`brace_import.py`.

`brace_import` installs a `sys.meta_path` finder that loads `.by` modules,
translates brace suites into indentation-based Python in memory, and compiles
them with the original `.by` filename. Translation preserves line numbers, so
tracebacks point at the original line in the `.by` file.

Tested on Python 3.14; requires Python 3.12+ (uses `typing.override`).

## Quick start

```bash
cd ~/shared/dev/bython-runtime-sample
python3 run.py
python3 python_client.py               # ordinary .py importing geometry.by
python3 run.py samples/error_demo.by   # deliberate traceback line check
python3 -m unittest discover -s tests -v
```

Expected `run.py` output includes:

```text
hello, Bython runtime!
countdown: [3, 2, 1]
triage: ['negative', 'zero', 'positive']
...
tags: ['alpha', 'beta']
message: tags=['alpha', 'beta'] word='{ not a suite }'
banner contains braces: True
```

## Importing `geometry.by` from ordinary Python

`python_client.py` is a normal `.py` script/module that imports the brace-syntax
geometry module. The key is importing `brace_import` first so the `.by` loader
is installed; after that the module name is simply `geometry` (not
`geometry.by`):

```python
import brace_import  # installs the .by import hook

from samples.shapes import geometry

print(geometry.__file__)                 # .../samples/shapes/geometry.by
print(geometry.Rectangle(3, 4).diagonal())
```

Run it as a script with `python3 python_client.py`, or import it as a module
from the project root:

```python
import python_client
print(python_client.build_report())
```

For a `.py` module elsewhere, it only needs to be able to import
`brace_import` and the package root (`samples`). If `geometry.py` is an
ordinary Python file rather than brace syntax, normal Python import rules apply
and the hook is not involved. Mixing works in the other direction too:
`geometry.by` imports the plain Python module `samples/shapes/plain_geometry.py`
without special handling.

## Three ways to load `.by` modules

1. **Explicit runtime module**

   ```python
   import brace_import          # installs the import hook
   import samples.hello as h    # loads samples/hello.by
   print(h.greet("runtime"))
   ```

2. **Runner for a main script**

   ```bash
   python3 run.py samples/app.by
   ```

   Import hooks do not handle a directly executed script, so `run.py` reads the
   script, translates it, and executes it with `__name__ == "__main__"`.

3. **Automatic startup via `PYTHONPATH`**

   ```bash
   PYTHONPATH=$PWD python3 -c \
     'import samples.hello as h; print(h.greet("sitecustomize"))'
   ```

   `sitecustomize.py` imports `brace_import` automatically when the project
   directory is on `PYTHONPATH`. Note that `python -S` skips this startup path.

## Layout

```text
brace_import.py        translator + meta-path finder/loader (the runtime module)
run.py                 runs a .by script as __main__
python_client.py       ordinary .py script/module importing geometry.by
sitecustomize.py       optional auto-install when directory is on PYTHONPATH
samples/
  __init__.by          package metadata
  app.by               main demo, imports the other samples
  allman_mixed.by      Allman and mixed K&R/Allman brace-style examples
  hello.by             if/elif/else, while, functions, f-strings
  literals.by          dict/set literals, braces in comments/strings, multiline strings
  error_demo.by        intentional exception for traceback line mapping
  shapes/
    __init__.by        relative import re-exports
    geometry.by        classes, math, loops, dict literals; imports plain_geometry.py
    plain_geometry.py  ordinary Python module imported by geometry.by
tests/
  test_brace_import.py translation, imports, runner, tracebacks, sitecustomize
```

## Editor, LSP, and debugging support

- The LSP proxy in `~/shared/dev/bython-lsp` drives basedpyright for `.by`
  files (diagnostics, hover, completion, definitions, references, rename,
  semantic tokens, etc.), including cross-language `.py` ↔ `.by` navigation.
- The VS Code extension in `~/shared/dev/vscode-bython` supplies syntax,
  LSP, and debugpy debugging; Neovim config in `~/.dotfiles/nvim` provides
  filetype/syntax and the `bython_basedpyright` client plus `dap`
  configurations.
- No `.pyi` stubs are needed: the LSP proxy translates `.by` modules into its
  mirror workspace and serves both `bython` and `python` documents. In VS Code,
  `.vscode/settings.json` enables `bython.lsp.includePython` and disables
  Pylance for this workspace (`python.languageServer: "None"`); in Neovim the
  `basedpyright` client automatically routes through the same proxy when the
  workspace contains `.by` files (ordinary Python-only projects keep using
  direct `basedpyright-langserver`). Ordinary `.py` files therefore resolve
  `.by` imports and types directly from `.by` source.
- Basedpyright defaults for `.by` files are `diagnosticMode: "openFilesOnly"`
  and `typeCheckingMode: "standard"`. Basedpyright's own default is
  `recommended`, which is much stricter and reports unknown/unannotated-type
  and implicit-override warnings. The samples are annotated so `standard` is
  clean; if you choose `recommended`/`strict`, explicitly type heterogeneous
  containers (e.g. `dict[str, tuple[float, ...]]`). Subclass overrides in the
  sample use `typing.override` (`@override`, Python 3.12+) so
  `reportImplicitOverride` is clean there too.

## Syntax used by the samples

```python
def classify(value) {
    if value < 0 {
        return "negative"
    } elif value == 0 {
        return "zero"
    } else {
        return "positive"
    }
}
```

- Opening suite braces may be K&R style (last code token on the header line)
  or Allman style (on its own line after the header). The two styles can be
  mixed freely in one file.
- In Allman style, blank lines and comment-only lines may appear between the
  header and its `{`.
- A closing suite `}` starts a line; `} else {` / `} elif ... {` on one line
  are supported, as are closed-brace and keyword combinations with the next
  `{` on its own line, e.g. `}` then `else` then `{`.
- Braces in dicts, sets, strings, f-strings, and comments are left alone by the
  tokenizer-aware translator.
- Triple-quoted string contents are preserved verbatim.
- Each input line maps to one output line for traceback/debugger line numbers.

### Limitations

- One-line brace suites such as `if x { y() }`, including Allman style split as
  `if x` then `{ y() }`, are not supported; the translator raises a descriptive
  `SyntaxError`. Keep `{` as the only code token on its line for Allman style,
  or at the end of the header for K&R style. Ordinary Python colon one-liners
  such as `if x: y()` pass through unchanged.
- Mixing colon/indentation suites with brace suites is not supported.
- A main `.by` script must be launched through `run.py` (or an equivalent
  launcher), because import hooks only apply to imported modules.
- External tools (linters, type checkers, IDEs) still see `.by` source and do
  not understand brace syntax unless taught about it; the included VS Code and
  Neovim setups provide syntax and basedpyright LSP support.
