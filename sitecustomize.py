"""Optional auto-install when this directory is on PYTHONPATH.

    PYTHONPATH=~/shared/dev/bython-runtime-sample python3 -c \
        'import samples.hello as h; print(h.greet("runtime"))'

For explicit use, just ``import brace_import`` before importing ``.by`` modules.
"""

import brace_import  # noqa: F401  (importing installs the import hook)
