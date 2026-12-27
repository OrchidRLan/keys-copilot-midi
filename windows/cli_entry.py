"""Console entry for scripts and MCP clients."""

import os
import sys

from keys_midi.cli import main

if sys.argv[1:2] == ["mcp"]:
    # The MCP transport wraps and closes the binary streams on shutdown.
    # Give it duplicate handles so the Windows bootloader can still flush stdout.
    original = sys.stdin, sys.stdout
    try:
        with (
            os.fdopen(os.dup(sys.stdin.fileno()), "r", encoding="utf-8") as reader,
            os.fdopen(os.dup(sys.stdout.fileno()), "w", encoding="utf-8") as writer,
        ):
            sys.stdin, sys.stdout = reader, writer
            main()
    finally:
        sys.stdin, sys.stdout = original
else:
    main()
