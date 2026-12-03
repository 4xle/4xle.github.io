"""Allow ``python -m docgraph``."""

import sys

from docgraph.cli import main

if __name__ == "__main__":
    sys.exit(main())
