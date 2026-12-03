"""Find and redact secrets in text using both detection strategies."""

from dataclasses import dataclass

from secret_guard.known_values import KnownSecrets
from secret_guard.patterns import ALLOWLIST, RULES, Rule

EXACT_RULE = "known-value"


@dataclass(frozen=True, slots=True)
class Finding:
    """Where a secret sits in a string. Deliberately carries no copy of the value."""

    rule: str
    start: int
    end: int


def _overlaps(start: int, end: int, spans: list[tuple[int, int]]) -> bool:
    return any(start < s_end and end > s_start for s_start, s_end in spans)


class Scanner:
    def __init__(self, known: KnownSecrets, rules: tuple[Rule, ...] = RULES) -> None:
        self._known = known.pattern()
        self._rules = rules

    def scan(self, text: str) -> list[Finding]:
        """Non-overlapping findings, sorted by position.

        Exact values are claimed first because they are certain; a format rule
        that overlaps an exact match would only produce a second, vaguer label
        for the same bytes.
        """
        findings: list[Finding] = []
        claimed: list[tuple[int, int]] = []

        if self._known is not None:
            for match in self._known.finditer(text):
                findings.append(Finding(EXACT_RULE, match.start(), match.end()))
                claimed.append(match.span())

        allowed = [m.span() for allow in ALLOWLIST for m in allow.finditer(text)]
        for rule in self._rules:
            for match in rule.regex.finditer(text):
                start, end = match.span(rule.group)
                if (
                    start == end
                    or _overlaps(start, end, claimed)
                    or _overlaps(start, end, allowed)
                ):
                    continue
                findings.append(Finding(rule.name, start, end))
                claimed.append((start, end))

        return sorted(findings, key=lambda f: f.start)

    def redact(self, text: str) -> tuple[str, list[Finding]]:
        """Replace each finding with ``[REDACTED:<rule>]``; nothing of the value survives."""
        findings = self.scan(text)
        if not findings:
            return text, findings
        pieces: list[str] = []
        cursor = 0
        for finding in findings:
            pieces.append(text[cursor : finding.start])
            pieces.append(f"[REDACTED:{finding.rule}]")
            cursor = finding.end
        pieces.append(text[cursor:])
        return "".join(pieces), findings
