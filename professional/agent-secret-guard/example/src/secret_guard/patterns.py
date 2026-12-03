"""A small pack of format-based secret detectors.

The rules follow the style popularised by gitleaks: each matches a vendor's
published token format (a fixed prefix plus a body of known length and
alphabet), or a contextual shape such as ``password@host`` in a URL.

Rules are ordered most specific first. When two rules match overlapping text,
the scanner keeps whichever was accepted first, so a narrow rule (Anthropic)
must sit above a broad one that would also match it (OpenAI-style ``sk-``).
"""

import re
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Rule:
    """One detector. ``group`` selects the capture group that holds the secret."""

    name: str
    regex: re.Pattern[str]
    group: int = 0


# Assembled from fragments so this source file does not itself contain a
# PEM header, which some repository scanners flag on sight.
_PEM_HEADER = "-----" + "BEGIN" + r"[ A-Z0-9]*" + "PRIVATE" + " KEY" + "-----"

RULES: tuple[Rule, ...] = (
    Rule("aws-access-key-id", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    Rule("github-fine-grained-pat", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{60,255}")),
    Rule("github-token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,255}\b")),
    Rule("gitlab-pat", re.compile(r"\bglpat-[A-Za-z0-9_-]{20,}")),
    Rule(
        "slack-webhook-url",
        re.compile(r"https://hooks\.slack\.com/services/[A-Za-z0-9_/-]{20,}"),
    ),
    Rule("slack-token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}")),
    Rule("stripe-key", re.compile(r"\b(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{20,}")),
    Rule("anthropic-api-key", re.compile(r"\bsk-ant-[A-Za-z0-9_-]{32,}")),
    Rule("openai-style-key", re.compile(r"\bsk-(?!ant-)(?:proj-)?[A-Za-z0-9_-]{32,}")),
    Rule("google-api-key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}")),
    Rule("private-key-block", re.compile(_PEM_HEADER)),
    Rule(
        "jwt",
        re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"),
    ),
    Rule("url-credentials", re.compile(r"://[^/\s:@]+:([^/\s@]{3,})@"), group=1),
    Rule(
        "bearer-token",
        re.compile(r"(?i)\bbearer\s+([A-Za-z0-9._~+/-]{20,}=*)"),
        group=1,
    ),
    Rule(
        "secret-assignment",
        re.compile(
            r"(?i)\b[A-Z0-9_]*(?:SECRET|TOKEN|PASSWORD|PASSWD|API_?KEY)[A-Z0-9_]*"
            r"""\s*[:=]\s*["']?([A-Za-z0-9/+_.-]{16,})"""
        ),
        group=1,
    ),
)

# Spans that look high-entropy but are routinely printed by legitimate tools.
# A UUID or a full git object id is never redacted by a format rule.
ALLOWLIST: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b",
        re.IGNORECASE,
    ),
    re.compile(r"\b[0-9a-f]{40}\b|\b[0-9a-f]{64}\b"),
)
