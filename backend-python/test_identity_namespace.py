"""Regression coverage for the staging-only legacy Identity namespace fence."""
import asyncio

import pytest

import auth
import users_store


@pytest.mark.parametrize("username", ["shadowops:staging:abc", " SHADOWOPS:STAGING:abc ", "shadowops:future"])
def test_staging_rejects_legacy_session_and_reset(monkeypatch, username):
    monkeypatch.setenv("MONGO_DB_NAME", "chess_study")
    old_token = auth.create_token(username, 0)
    old_reset = auth.create_password_reset_token(username, "hash")
    assert auth.verify_token(old_token) == username
    assert auth.verify_password_reset_token(old_reset, "hash") == username

    monkeypatch.setenv("MONGO_DB_NAME", "chess_study_staging")
    assert auth.verify_token(old_token) is None
    assert auth.verify_password_reset_token(old_reset, "hash") is None
    with pytest.raises(ValueError):
        auth.create_token(username)
    with pytest.raises(ValueError):
        auth.create_password_reset_token(username, "hash")
    assert auth.verify_token(auth.create_token("alice", 0)) == "alice"


def test_staging_rejects_legacy_account_operations_before_storage(monkeypatch):
    monkeypatch.setenv("MONGO_DB_NAME", "chess_study_staging")
    username = "shadowops:staging:abc"

    async def unexpected_collection():
        raise AssertionError("reserved account touched storage")

    monkeypatch.setattr(users_store, "_get_collection", unexpected_collection)

    async def check():
        assert await users_store.get_user(username) is None
        assert await users_store.get_auth_state(username) == (False, 0)
        with pytest.raises(users_store.ReservedIdentityName):
            await users_store.create_user(username, "hash")
        with pytest.raises(users_store.ReservedIdentityName):
            await users_store.update_password(username, "hash")
        with pytest.raises(users_store.ReservedIdentityName):
            await users_store.update_email(username, "a@example.org")
        with pytest.raises(users_store.ReservedIdentityName):
            await users_store.delete_user(username)

    asyncio.run(check())
