"""Compatibility endpoints for the retired Facebook Groups API."""
from fastapi import APIRouter, HTTPException

router = APIRouter()


@router.post("/probe/groups", status_code=410)
@router.post("/groups/list", status_code=410)
@router.post("/probe/groups/batch", status_code=410)
def retired_groups_api():
    raise HTTPException(410, "Meta retired the Groups API. Connect a Facebook Page instead.")
