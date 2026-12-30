"""AiDW command-line entry point."""
import sys

if sys.version_info < (3, 11):
    sys.exit("AiDW requires Python 3.11+ (uses tomllib).")

from aidw_core.cli.bootstrap import main

if __name__ == "__main__":
    sys.exit(main())
