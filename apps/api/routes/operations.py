from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from core.registry import get_registry

router = APIRouter(tags=["operations"])


@router.get("/operations")
def list_operations() -> list[dict[str, Any]]:
    """All registered operations with JSON Schema for their parameters."""
    return get_registry().describe()
