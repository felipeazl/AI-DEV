"""Metadata at the start of a delegated task."""
import re


def task_headers(task):
    """Read only the leading metadata block, leaving later task text untouched."""
    headers = {}
    for line in task.splitlines():
        match = re.match(r"^(AiDW-(?:Systems|MCP))", line)
        if not match:
            break
        name = match.group(1)
        headers.setdefault(name, []).append(line)
    return headers
