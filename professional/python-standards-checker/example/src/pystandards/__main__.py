"""Allow ``python -m pystandards``."""

import sys

from pystandards.cli import main

if __name__ == "__main__":
    sys.exit(main())
