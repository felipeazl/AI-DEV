"""Domain-level setup helpers for integration tests."""

import os
from unittest.mock import patch

from support.apply_support import load_aidw
from support.profiling import measured


@measured("seed_demand")
def seed_demand(root, demand, **fields):
    aidw = load_aidw(root)
    with patch.dict(os.environ):
        os.environ.pop("CLAUDE_CODE_SESSION_ID", None)
        result = aidw.demand_set(aidw.load_config(), demand, **fields)
    if not result.get("ok"):
        raise AssertionError("Demand setup failed: " + result.get("error", "unknown error"))
    return result
