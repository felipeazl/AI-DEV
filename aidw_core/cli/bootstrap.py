"""AiDW bootstrap."""

import sys

from aidw_core.cli.dispatch import build_parser, dispatch
from aidw_core.workspace.demands import STALE_DAYS
from aidw_core.routing.models import EFFORTS
from aidw_core.config.defaults import (
    DEMAND_STATUS,
    EXECUTION_PROVIDERS,
    PROVIDERS,
    SESSION_ENV,
)
from aidw_core.execution.providers import ADAPTERS


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = build_parser(providers=PROVIDERS, execution_providers=EXECUTION_PROVIDERS,
                          demand_status=DEMAND_STATUS, stale_days=STALE_DAYS, session_env=SESSION_ENV,
                          adapters=ADAPTERS, efforts=EFFORTS)
    return dispatch(parser.parse_args())
