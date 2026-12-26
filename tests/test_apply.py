"""Compatibility entry point for the split test suite."""
import importlib
import inspect
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

if __name__ == "__main__":
    if "--update" in sys.argv:
        sys.argv.remove("--update")
        os.environ["AIDW_UPDATE_GOLDEN"] = "1"
    for path in Path(__file__).parent.rglob("test_*.py"):
        if path.stem == "test_apply":
            continue
        module = importlib.import_module(".".join(path.relative_to(Path(__file__).parent).with_suffix("").parts))
        for name, value in vars(module).items():
            if inspect.isclass(value) and issubclass(value, unittest.TestCase) and value.__module__ == module.__name__:
                globals()[name] = value
    unittest.main(verbosity=2)
