"""One tool server, two audiences.

An internal engineer and the customer-facing agent call the same tool
definitions, so there is one source of truth. What differs is the profile:
which tools are listed, which arguments the caller may set, and who supplies
identity. The external profile hides identity arguments and injects them from
the authenticated request, and hard-denies tools meant for engineers.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

from domainagent.hidden import ContextSource, HiddenParamConfig, HiddenParamProxy
from domainagent.tools import Backend, BackendError, Decision, ToolPolicy, ToolSchema

INTERNAL_ONLY = ("audit_dump",)


@dataclass(frozen=True)
class AudienceProfile:
    name: str
    hidden: frozenset[str]
    defaults: Mapping[str, Any]
    disallowed: tuple[str, ...]

    def policy(self) -> ToolPolicy:
        return ToolPolicy(disallowed=self.disallowed)

    def config(self) -> HiddenParamConfig:
        return HiddenParamConfig(hidden=self.hidden, defaults=self.defaults)


INTERNAL = AudienceProfile("internal", frozenset(), {}, ())
EXTERNAL = AudienceProfile(
    "external",
    frozenset({"tenant_id", "include_internal_notes"}),
    {"include_internal_notes": False},
    INTERNAL_ONLY,
)
PROFILES = {INTERNAL.name: INTERNAL, EXTERNAL.name: EXTERNAL}


class AudienceSurface:
    """The tool surface one audience sees, built over a shared backend."""

    def __init__(self, backend: Backend, profile: AudienceProfile, source: ContextSource) -> None:
        self.profile = profile
        self._backend = backend
        self._policy = profile.policy()
        self._proxy = HiddenParamProxy(backend, profile.config(), source)

    def schemas(self) -> list[ToolSchema]:
        shown = set(self._policy.visible([s.name for s in self._backend.schemas()]))
        return [s for s in self._proxy.visible_schemas() if s.name in shown]

    def call(self, tool: str, args: Mapping[str, Any]) -> str:
        """Deny first, then merge hidden params, then call. A denied tool never reaches the backend."""
        if self._policy.decide(tool) is Decision.DENY:
            raise BackendError(f"403 {tool} is not available to the {self.profile.name} audience")
        return self._proxy.call(tool, args)
