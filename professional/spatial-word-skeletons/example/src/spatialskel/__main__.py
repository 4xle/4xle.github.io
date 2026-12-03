"""Allow ``python -m spatialskel``."""

import sys

from spatialskel.cli import main

if __name__ == "__main__":
    sys.exit(main())
