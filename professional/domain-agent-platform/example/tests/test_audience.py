import pytest

from domainagent.audience import EXTERNAL, INTERNAL, AudienceSurface
from domainagent.hidden import ContextVarSource, bind_context
from domainagent.tools import BackendError
from domainagent.toy import build_backend


def surface(profile):
    return AudienceSurface(build_backend([]), profile, ContextVarSource())


def names(profile):
    return {schema.name for schema in surface(profile).schemas()}


def test_same_tool_definitions_serve_both_audiences():
    assert names(EXTERNAL) < names(INTERNAL)
    assert names(INTERNAL) - names(EXTERNAL) == {"audit_dump"}


def test_external_cannot_call_internal_only_tool():
    with pytest.raises(BackendError, match="403"):
        surface(EXTERNAL).call("audit_dump", {"table": "hives"})


def test_internal_can_call_internal_only_tool():
    assert "all tenants" in surface(INTERNAL).call("audit_dump", {"table": "hives"})


def test_external_cannot_override_injected_params():
    with bind_context({"tenant_id": "tenant-a"}):
        text = surface(EXTERNAL).call(
            "hive_status",
            {"hive_id": "h2", "tenant_id": "tenant-b", "include_internal_notes": True},
        )
    assert text == "hive h2 not found"


def test_internal_caller_supplies_identity_and_may_read_notes():
    text = surface(INTERNAL).call(
        "hive_status", {"hive_id": "h2", "tenant_id": "tenant-b", "include_internal_notes": True}
    )
    assert "INTERNAL" in text


def test_external_surface_hides_identity_arguments():
    for schema in surface(EXTERNAL).schemas():
        assert "tenant_id" not in schema.params
    shown = {s.name: s for s in surface(INTERNAL).schemas()}
    assert "tenant_id" in shown["hive_status"].params
