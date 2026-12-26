"""Mask secrets in text before it is copied into knowledge artifacts."""

from __future__ import annotations

import re

MASK = "[REMOVED]"

_PRIVATE_KEY_RE = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]+?-----END [A-Z ]*PRIVATE KEY-----")

_URL_CREDENTIALS_RE = re.compile(r"(?P<prefix>[A-Za-z][A-Za-z0-9+.-]*://)(?P<creds>[^\s/@:]+:[^\s/@]+)@")

# A sensitive field name (optionally quoted, as in JSON) followed by `=` or `:` and its value; `tokens` (a count) does
# not match. The prefix (`Hub:Token`, `X-Api-Key`) is bounded so a long line stays linear.
_KEY_VALUE_RE = re.compile(
    r"""(?<![A-Za-z0-9_])(?P<prefix>(?P<quote>["']?)(?P<key>[A-Za-z0-9_.:-]{0,40}?"""
    r"""(?:password|passwd|pwd|senha|secret|api[_ -]?key|token))(?P=quote)[ \t]*(?P<sep>[:=])[ \t]*)"""
    r"""(?P<value>"(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*'|`[^`\n]*`|[^\s,;'"<>`]+)""",
    re.IGNORECASE,
)

_BEARER_RE = re.compile(r"(?P<prefix>\bBearer\s+)(?P<value>[A-Za-z0-9._~+/-]{20,}=*)", re.I)

_JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}")

_PREFIX_RE = re.compile(
    r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9_-]{16,}|AKIA[0-9A-Z]{16})"
)

_CPF_RE = re.compile(r"\b(?!000\.000\.000)\d{3}\.\d{3}\.\d{3}-\d{2}\b")

_PLACEHOLDER_RE = re.compile(
    r"(?:\$\{[^{}]*\}|\$env:[A-Za-z_]\w*|\$\([^()]*\)|%[^%]+%|<[^<>]*>|\{\{[^{}]*\}\}|\*+|x+|\.\.\.)",
    re.I,
)

_CODE_RE = re.compile(r"(?:[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+;?|[A-Za-z_][\w.]*[\(\[].*)")

# `file.cs:12-20`, a path or a route: evidence of a finding, not a secret
_REFERENCE_RE = re.compile(r".*\.[a-z]{1,6}(?::\d[\d,-]*)?|[\w.@-]*(?:/[\w.@{}-]*)+", re.I)

_NOT_SECRET_VALUES = {
    "true", "false", "null", "none", "undefined", "sim", "não", "nao", "string", "password", "senha",
    "changeme", "...",
}


def _is_placeholder(raw: str, keyed: bool = True) -> bool:
    value = raw
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        value = value[1:-1]
    if not value or value == MASK:
        return True
    if _PLACEHOLDER_RE.fullmatch(value):
        return True
    if value.lower() in _NOT_SECRET_VALUES:
        return True
    return keyed and bool(_CODE_RE.fullmatch(value))


def _looks_secret(key: str, sep: str, raw: str) -> bool:
    """The reports are prose about code: `token: Service.cs:12` or "the token: optional" is not a secret. A quoted
    literal or an assignment is taken as one; after a bare `:` the value must mix letters with digits or symbols."""
    if key.lower().endswith("publickeytoken") or _is_placeholder(raw):
        return False
    quoted = raw[0] in "\"'"
    value = raw.strip("\"'`*.)]}")
    if len(value) < 4 or _REFERENCE_RE.fullmatch(value) or _is_placeholder(value):
        return False
    if value.isdigit():
        return sep == "=" and not key.lower().endswith("token")
    if " " in value:
        return False
    return quoted or sep == "=" or bool(re.search(r"[A-Za-z]", value) and re.search(r"[\d!@#$%&?+]", value))


def _mask_value(raw: str) -> str:
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "\"'`":
        return raw[0] + MASK + raw[-1]
    return MASK


def redact(text: str) -> tuple[str, int]:
    """Replace secret values with `[REMOVED]`, keeping field names. Returns the new text and how many values were
    masked."""
    if not text:
        return text, 0
    count = 0

    def replace_whole(match: re.Match) -> str:
        nonlocal count
        value = match.group(0)
        if _is_placeholder(value, keyed=False):
            return value
        count += 1
        return MASK

    def replace_url(match: re.Match) -> str:
        nonlocal count
        if _is_placeholder(match.group("creds"), keyed=False):
            return match.group(0)
        count += 1
        return match.group("prefix") + MASK + "@"

    def replace_key_value(match: re.Match) -> str:
        nonlocal count
        value = match.group("value")
        if not _looks_secret(match.group("key"), match.group("sep"), value):
            return match.group(0)
        count += 1
        return match.group("prefix") + _mask_value(value)

    def replace_bearer(match: re.Match) -> str:
        nonlocal count
        if _is_placeholder(match.group("value"), keyed=False):
            return match.group(0)
        count += 1
        return match.group("prefix") + MASK

    text = _PRIVATE_KEY_RE.sub(replace_whole, text)
    text = _BEARER_RE.sub(replace_bearer, text)
    text = _URL_CREDENTIALS_RE.sub(replace_url, text)
    text = _KEY_VALUE_RE.sub(replace_key_value, text)
    text = _JWT_RE.sub(replace_whole, text)
    text = _PREFIX_RE.sub(replace_whole, text)
    text = _CPF_RE.sub(replace_whole, text)
    return text, count
