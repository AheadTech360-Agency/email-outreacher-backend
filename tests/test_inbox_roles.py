"""dependencies.require_seller (specs/003-master-inbox FR-017): Sales, Management and admins answer, tag, forward,
archive and unsubscribe from the Master Inbox; a Prospector can't."""

from uuid import uuid4

import pytest
from fastapi import HTTPException

from dependencies import require_seller
from services.auth import CurrentUser


@pytest.mark.parametrize("role", ["sales", "management", "admin"])
def test_sales_and_above_get_through(role: str) -> None:
    user = CurrentUser(uuid4(), f"{role}@example.com", role.title(), role)
    assert require_seller(user) is user


def test_a_prospector_is_refused() -> None:
    with pytest.raises(HTTPException) as refused:
        require_seller(CurrentUser(uuid4(), "p@example.com", "Prospector", "prospector"))
    assert refused.value.status_code == 403
    assert "Sales, Management and admins" in refused.value.detail
