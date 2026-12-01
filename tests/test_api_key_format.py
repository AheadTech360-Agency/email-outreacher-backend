"""specs/008-security-team T003 (research R3): API keys are cbk_ + random, kept only as a hash and a prefix."""

import hashlib

from services.api_keys import hash_key, new_key


def test_a_new_key_and_what_is_kept_of_it() -> None:
    key, prefix, digest = new_key()
    assert key.startswith("cbk_") and len(key) > 40
    assert prefix == key[:8]
    assert digest == hashlib.sha256(key.encode()).hexdigest() == hash_key(key)
    assert key not in (prefix, digest)


def test_keys_are_unique() -> None:
    assert len({new_key()[0] for _ in range(50)}) == 50
