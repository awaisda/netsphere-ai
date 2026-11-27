"""Unit tests for fixes that don't need a database."""
import ipaddress
import uuid
from datetime import datetime, timezone

import pytest
from starlette.routing import compile_path

from app.core import security
from app.models import NetworkNode, NodeTypeEnum
from app.schemas import NodeCreate, NodeResponse, PaginatedResponse, UserResponse


def test_password_hashing_roundtrip():
    hashed = security.get_password_hash("Correct-Horse-9!")
    assert security.verify_password("Correct-Horse-9!", hashed)
    assert not security.verify_password("wrong", hashed)
    assert not security.verify_password("", hashed)


def test_long_secrets_do_not_crash_bcrypt():
    # bcrypt>=4.1 raises for >72 bytes; passwords are truncated deliberately.
    hashed = security.get_password_hash("x" * 200)
    assert security.verify_password("x" * 200, hashed)


def test_refresh_tokens_are_unique_and_hashable():
    user_id = uuid.uuid4()
    first, second = security.create_refresh_token(user_id), security.create_refresh_token(user_id)
    assert first != second  # jti makes same-second tokens distinct
    assert security.verify_token_hash(first, security.hash_token(first))
    assert not security.verify_token_hash(second, security.hash_token(first))


def test_invalid_token_raises_value_error_not_attribute_error():
    with pytest.raises(ValueError):
        security.decode_token("not-a-jwt")


def test_access_token_roundtrip():
    user_id = uuid.uuid4()
    payload = security.decode_token(security.create_access_token(user_id, roles=["admin"]))
    assert payload.sub == str(user_id) and payload.type == "access" and payload.roles == ["admin"]


def test_api_key_prefix_matches_lookup_length():
    key, key_hash, prefix = security.generate_api_key()
    assert key[:12] == prefix  # deps.py looks keys up by key[:12]
    assert security.verify_api_key(key, key_hash)


def test_enum_columns_store_values_matching_migration():
    column_type = NetworkNode.__table__.c.node_type.type
    assert list(column_type.enums) == [member.value for member in NodeTypeEnum]


def test_response_schema_stringifies_ip_objects_and_reads_metadata_():
    node = NetworkNode(
        id=uuid.uuid4(), name="r1", node_type="router", status="online",
        management_ip=ipaddress.ip_address("10.0.0.1"), metadata_={"rack": "A1"}, labels=[],
        created_at=datetime.now(timezone.utc), updated_at=datetime.now(timezone.utc),
    )
    dumped = NodeResponse.model_validate(node).model_dump(by_alias=True)
    assert dumped["management_ip"] == "10.0.0.1"
    assert dumped["metadata"] == {"rack": "A1"}


def test_create_schema_maps_metadata_to_orm_attribute():
    data = NodeCreate.model_validate({"name": "r1", "node_type": "router", "metadata": {"a": 1}}).model_dump()
    assert data["metadata_"] == {"a": 1} and "metadata" not in data


def test_paginated_response_serialises_through_item_schema():
    user = type("U", (), dict(
        id=uuid.uuid4(), email="a@b.local", username="a", full_name=None, is_active=True,
        is_superuser=False, mfa_enabled=False, last_login=None, created_at=datetime.now(timezone.utc),
    ))()
    page = PaginatedResponse[UserResponse](items=[user], total=1, page=1, page_size=20, pages=1)
    assert page.model_dump()["items"][0]["email"] == "a@b.local"


def test_static_routes_are_not_shadowed_by_path_params():
    import importlib
    import pkgutil

    import app.api.v1 as v1

    for module_info in pkgutil.iter_modules(v1.__path__):
        router = getattr(importlib.import_module(f"app.api.v1.{module_info.name}"), "router", None)
        routes = [(r.path, r.methods) for r in getattr(router, "routes", []) if hasattr(r, "methods")]
        for index, (path, methods) in enumerate(routes):
            pattern, _, _ = compile_path(path)
            for later_path, later_methods in routes[index + 1:]:
                shadowed = methods & later_methods and later_path != path and pattern.match(later_path)
                assert not shadowed, f"{module_info.name}: {path} shadows {later_path}"
