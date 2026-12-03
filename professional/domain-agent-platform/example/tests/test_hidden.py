from domainagent.audience import EXTERNAL
from domainagent.hidden import ContextVarSource, HiddenParamProxy, bind_context
from domainagent.toy import build_backend


def make_proxy() -> HiddenParamProxy:
    return HiddenParamProxy(build_backend([]), EXTERNAL.config(), ContextVarSource())


def test_hidden_names_removed_from_visible_schema():
    for schema in make_proxy().visible_schemas():
        assert "tenant_id" not in schema.params
        assert "include_internal_notes" not in schema.params
        assert "tenant_id" not in schema.required


def test_model_cannot_override_injected_identity():
    proxy = make_proxy()
    with bind_context({"tenant_id": "tenant-a"}):
        args = proxy.build_args("hive_status", {"hive_id": "h2", "tenant_id": "tenant-b"})
        assert args["tenant_id"] == "tenant-a"
        assert (
            proxy.call("hive_status", {"hive_id": "h2", "tenant_id": "tenant-b"})
            == "hive h2 not found"
        )


def test_model_cannot_switch_on_hidden_flag():
    proxy = make_proxy()
    with bind_context({"tenant_id": "tenant-a"}):
        text = proxy.call("hive_status", {"hive_id": "h1", "include_internal_notes": True})
    assert "INTERNAL" not in text


def test_bug_one_injection_scoped_to_declared_params():
    # Injecting an undeclared param made strict endpoints answer 400.
    with bind_context({"tenant_id": "tenant-a"}):
        args = make_proxy().build_args("forage_calendar", {"region": "north"})
    assert args == {"region": "north"}


def test_bug_two_static_hidden_default_is_applied():
    with bind_context({"tenant_id": "tenant-a"}):
        args = make_proxy().build_args("hive_status", {"hive_id": "h1"})
    assert args["include_internal_notes"] is False


def test_bug_three_false_is_a_real_value_and_none_is_not():
    with bind_context({"tenant_id": "tenant-a"}):
        args = make_proxy().build_args("hive_status", {"hive_id": "h1", "include_history": None})
        assert "include_history" not in args
        args = make_proxy().build_args("hive_status", {"hive_id": "h1", "include_history": False})
        assert args["include_history"] is False


def test_without_request_context_identity_is_missing_not_guessed():
    found = make_proxy().problems("hive_status", {"hive_id": "h1", "tenant_id": "tenant-a"})
    assert "400 missing argument: tenant_id" in found


def test_context_is_reset_after_the_block():
    proxy = make_proxy()
    with bind_context({"tenant_id": "tenant-a"}):
        pass
    assert "tenant_id" not in proxy.build_args("hive_status", {"hive_id": "h1"})
