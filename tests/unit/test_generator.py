"""OpenAPI -> tool generation: schema mapping and edge cases (spec 7)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from mcp_gateway.config.models import ApiConfig
from mcp_gateway.openapi.generator import clean_schema, generate_tools
from mcp_gateway.openapi.loader import OpenApiError, load_openapi
from tests.conftest import FIXTURES

SPECS = FIXTURES / "specs"


def api(**overrides: Any) -> ApiConfig:
    data: dict[str, Any] = {
        "id": "edge",
        "display_name": "Edge",
        "openapi": {"source": "edge_cases.yaml"},
        "upstream": {"base_url": "https://api.example.com"},
    }
    data.update(overrides)
    return ApiConfig.model_validate(data)


def gen(spec: str = "edge_cases.yaml", **overrides: Any) -> Any:
    return generate_tools(api(**overrides), load_openapi(SPECS / spec))


def by_name(result: Any) -> dict[str, Any]:
    return {t.name: t for t in result.tools}


def test_unsupported_operations_are_skipped_with_warnings() -> None:
    result = gen()
    names = by_name(result)
    assert "edge__upload_thing" not in names
    assert "edge__needs_cookie" not in names
    assert any("multipart/form-data" in w for w in result.warnings)
    assert any("cookie" in w for w in result.warnings)


def test_param_clash_prefixed_with_location_and_header_deny_list() -> None:
    t = by_name(gen())["edge__get_node"]
    props = t.input_schema["properties"]
    assert {"path_id", "query_id", "header_X-Trace", "score"} <= set(props)
    assert "header_Authorization" not in props  # deny list
    assert t.input_schema["required"] == ["path_id"]
    locs = {p.prop: (p.location, p.wire_name) for p in t.params}
    assert locs["path_id"] == ("path", "id")
    assert locs["query_id"] == ("query", "id")


def test_nullable_and_exclusive_minimum_converted() -> None:
    props = by_name(gen())["edge__get_node"].input_schema["properties"]
    assert props["query_id"]["type"] == ["integer", "null"]
    assert props["score"]["exclusiveMinimum"] == 0
    assert "minimum" not in props["score"]
    assert props["score"]["examples"] == [3]


def test_body_schema_resolved_readonly_dropped_and_recursion_cut() -> None:
    t = by_name(gen())["edge__put_node"]
    body = t.input_schema["properties"]["body"]
    assert t.input_schema["required"] == ["id", "body"]  # path-level param inherited
    assert "id" not in body["properties"]  # readOnly dropped from request schema
    assert body["required"] == ["name"]
    assert "x-internal" not in body["properties"]["name"]
    # recursion is cut at depth 3
    node = body
    for _ in range(3):
        node = node["properties"]["parent"]
    assert node == {"type": "object", "description": "(recursive, truncated)"}
    assert body["properties"]["tags"]["examples"] == [["a", "b"]]


def test_form_body_and_relative_file_ref() -> None:
    names = by_name(gen())
    assert names["edge__submit_form"].body.content_type == "application/x-www-form-urlencoded"
    assert names["edge__uses_external_ref"].input_schema["properties"]["limit"]["maximum"] == 100


def test_long_generated_names_truncated_with_hash() -> None:
    long_tools = [n for n in by_name(gen()) if n.startswith("edge__get_this_is")]
    assert len(long_tools) == 1
    name = long_tools[0]
    assert len(name) == 64
    assert name[-7] == "_"


def test_annotations_by_method() -> None:
    names = by_name(gen())
    assert names["edge__get_node"].annotations["readOnlyHint"] is True
    put = names["edge__put_node"].annotations
    assert put["readOnlyHint"] is False and put["idempotentHint"] is True


def test_name_collision_is_an_error_with_suggestion() -> None:
    with pytest.raises(OpenApiError, match=r"collides.*overrides"):
        gen("collision.yaml", openapi={"source": "collision.yaml"})


def test_name_collision_resolved_by_override() -> None:
    result = gen("collision.yaml", tools={"overrides": {"list_things": {"name": "list_things_b"}}})
    assert set(by_name(result)) == {"edge__list_things", "edge__list_things_b"}


def test_unknown_override_key_is_an_error() -> None:
    with pytest.raises(OpenApiError, match="does not match any operationId"):
        gen(tools={"overrides": {"getNodez": {"name": "x"}}})


def test_include_exclude_matchers() -> None:
    result = gen(tools={"include": [{"path": "/nodes/**"}], "exclude": [{"method": "PUT"}]})
    assert set(by_name(result)) == {"edge__get_node"}
    result = gen(tools={"include": [{"operation_id": "*Node"}]})
    assert set(by_name(result)) == {"edge__get_node", "edge__put_node"}


def test_overrides_apply() -> None:
    result = gen(tools={"overrides": {"getNode": {"name": "fetch", "description": "Custom.", "read_only": False}}})
    t = by_name(result)["edge__fetch"]
    assert t.description == "Custom.\n\nHTTP: GET /nodes/{id}"
    assert t.annotations["readOnlyHint"] is False


def test_swagger2_rejected() -> None:
    with pytest.raises(OpenApiError, match=r"Swagger 2\.0"):
        load_openapi(SPECS / "swagger2.yaml")


def test_remote_ref_rejected() -> None:
    with pytest.raises(OpenApiError, match="remote \\$ref"):
        gen("remote_ref.yaml")


def test_ref_outside_folder_rejected(tmp_path: Path) -> None:
    spec = tmp_path / "api" / "spec.yaml"
    spec.parent.mkdir()
    (tmp_path / "secret.yaml").write_text("x: 1\n")
    spec.write_text(
        "openapi: 3.1.0\ninfo: {title: t, version: '1'}\npaths:\n  /x:\n    get:\n      parameters:\n"
        "        - $ref: '../secret.yaml#/x'\n      responses: {'200': {description: ok}}\n"
    )
    with pytest.raises(OpenApiError, match="outside the API folder"):
        generate_tools(api(), load_openapi(spec))


def test_clean_schema_31_untouched_nullable_semantics() -> None:
    assert clean_schema({"type": ["string", "null"]}, is_30=False) == {"type": ["string", "null"]}
    assert clean_schema({"type": "string", "nullable": True, "enum": ["a"]}, is_30=True) == {
        "type": ["string", "null"],
        "enum": ["a", None],
    }


def test_description_truncated_to_1024() -> None:
    from mcp_gateway.openapi.generator import _description

    d = _description({"summary": "s", "description": "x" * 5000}, None, "GET", "/p")
    assert len(d) <= 1024 and d.endswith("HTTP: GET /p")
