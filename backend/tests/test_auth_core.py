from agent_platform.security.auth import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)
from agent_platform.app.config import Settings


def test_password_roundtrip():
    hashed = hash_password("pa$$word")
    assert hashed != "pa$$word"
    assert verify_password("pa$$word", hashed)
    assert not verify_password("wrong", hashed)
    assert not verify_password("x", "not-a-hash")


def test_token_roundtrip_and_expiry():
    settings = Settings(jwt_secret="unit-test", jwt_expire_minutes=60)
    token = create_access_token("u1", "alice", "user", settings)
    payload = decode_access_token(token, settings)
    assert payload is not None
    assert payload["sub"] == "u1"
    assert payload["role"] == "user"

    expired = create_access_token(
        "u1", "alice", "user", settings, expires_minutes=-1
    )
    assert decode_access_token(expired, settings) is None


def test_token_rejected_with_other_secret():
    a = Settings(jwt_secret="a")
    b = Settings(jwt_secret="b")
    token = create_access_token("u1", "alice", "user", a)
    assert decode_access_token(token, b) is None
