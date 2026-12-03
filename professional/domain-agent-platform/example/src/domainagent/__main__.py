"""Allow ``python -m domainagent``."""

import sys

from domainagent.cli import main

if __name__ == "__main__":
    sys.exit(main())
