from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.api.schemas.facebook_probe import (
    FacebookGroupProbeRequest,
    FacebookGroupProbeResponse,
    FacebookProbeError,
    FacebookListGroupsRequest,
    FacebookListGroupsResponse,
    FacebookGroupInfo,
    FacebookGroupProbeBatchRequest,
    FacebookGroupProbeBatchResponse,
)
from backend.db.session import get_db
from backend.models.page import Page
from backend.security.crypto import decrypt_token
from config.settings import settings


router = APIRouter()


def _graph_base() -> str:
    version = (getattr(settings, "facebook_graph_api_version", None) or "v23.0").strip()
    if not version.startswith("v"):
        version = f"v{version}"
    return f"https://graph.facebook.com/{version}"


def _parse_graph_error(*, http_status: int, body: dict[str, Any] | None) -> FacebookProbeError:
    err = (body or {}).get("error") if isinstance(body, dict) else None
    if not isinstance(err, dict):
        return FacebookProbeError(http_status=http_status, raw=body or {})
    return FacebookProbeError(
        http_status=http_status,
        error_type=str(err.get("type") or "") or None,
        error_code=int(err["code"]) if str(err.get("code") or "").isdigit() else None,
        error_subcode=int(err["error_subcode"]) if str(err.get("error_subcode") or "").isdigit() else None,
        message=str(err.get("message") or "") or None,
        raw=body or {},
    )


@router.post("/probe/groups", response_model=FacebookGroupProbeResponse)
def probe_groups(payload: FacebookGroupProbeRequest, db: Session = Depends(get_db)) -> FacebookGroupProbeResponse:
    """
    Capability probe for Facebook Groups.

    This does not post anything. It only attempts read calls and returns the exact Graph error payload so we can tell
    whether it's a permission/app-review limitation or an unsupported endpoint for the provided token.
    """
    group_id = (payload.group_id or "").strip()
    if not group_id:
        raise HTTPException(status_code=400, detail="group_id is required")

    token = (payload.user_access_token or "").strip()
    token_source = "user_access_token"

    if not token:
        if payload.page_internal_id is None:
            raise HTTPException(status_code=400, detail="Provide user_access_token or page_internal_id")
        page = db.get(Page, int(payload.page_internal_id))
        if not page:
            raise HTTPException(status_code=404, detail="Page not found")
        if page.user_id != payload.user_id:
            raise HTTPException(status_code=403, detail="Page does not belong to user")
        token = decrypt_token(page.access_token)
        token_source = f"page_access_token(page_internal_id={page.id})"

    import requests

    base = _graph_base()

    def _get(path: str, params: dict[str, Any]) -> tuple[int, dict[str, Any] | None]:
        url = f"{base}/{path.lstrip('/')}"
        resp = requests.get(url, params=params, timeout=30)
        try:
            j = resp.json()
        except ValueError:
            j = {"raw_text": resp.text[:2000]}
        return resp.status_code, j if isinstance(j, dict) else {"data": j}

    # 1) Group object basics
    st1, obj = _get(group_id, {"fields": "id,name,privacy", "access_token": token})
    if st1 >= 400:
        return FacebookGroupProbeResponse(
            ok=False,
            group_id=group_id,
            token_source=token_source,
            error=_parse_graph_error(http_status=st1, body=obj),
        )

    # 2) Feed sample (1 item)
    st2, feed = _get(f"{group_id}/feed", {"limit": 1, "access_token": token})
    if st2 >= 400:
        return FacebookGroupProbeResponse(
            ok=False,
            group_id=group_id,
            token_source=token_source,
            group_object=obj,
            error=_parse_graph_error(http_status=st2, body=feed),
        )

    # 3) Optional post test (must be explicitly confirmed)
    if payload.include_post_test and payload.confirm_post_test:
        msg = (payload.post_message or "").strip() or "[agentic probe] test post (you can delete this)"
        url = f"{base}/{group_id}/feed"
        resp = requests.post(url, data={"message": msg, "access_token": token}, timeout=30)
        try:
            j = resp.json()
        except ValueError:
            j = {"raw_text": resp.text[:2000]}
        if resp.status_code >= 400:
            return FacebookGroupProbeResponse(
                ok=False,
                group_id=group_id,
                token_source=token_source,
                group_object=obj,
                feed_sample=feed,
                error=_parse_graph_error(http_status=resp.status_code, body=j if isinstance(j, dict) else {"data": j}),
            )
        # attach post result for visibility
        return FacebookGroupProbeResponse(ok=True, group_id=group_id, token_source=token_source, group_object=obj, feed_sample={"probe_post_result": j, **(feed or {})})

    return FacebookGroupProbeResponse(ok=True, group_id=group_id, token_source=token_source, group_object=obj, feed_sample=feed)


@router.post("/groups/list", response_model=FacebookListGroupsResponse)
def list_groups(payload: FacebookListGroupsRequest) -> FacebookListGroupsResponse:
    """
    List groups for the provided user access token (not stored).

    Note: This call may be restricted by permissions/app review.
    """
    token = (payload.user_access_token or "").strip()
    if not token:
        raise HTTPException(status_code=400, detail="user_access_token is required")

    import requests

    base = _graph_base()
    url = f"{base}/me/groups"

    params: dict[str, Any] = {
        "access_token": token,
        "fields": "id,name,privacy,administrator",
        "limit": min(int(payload.limit or 25), 200),
    }

    resp = requests.get(url, params=params, timeout=30)
    try:
        j = resp.json()
    except ValueError:
        j = {"raw_text": resp.text[:2000]}
    if resp.status_code >= 400:
        return FacebookListGroupsResponse(ok=False, groups=[], error=_parse_graph_error(http_status=resp.status_code, body=j if isinstance(j, dict) else {"data": j}))

    groups: list[FacebookGroupInfo] = []
    for item in (j.get("data") or []) if isinstance(j, dict) else []:
        if not isinstance(item, dict):
            continue
        gid = str(item.get("id") or "").strip()
        if not gid:
            continue
        groups.append(
            FacebookGroupInfo(
                id=gid,
                name=item.get("name"),
                privacy=item.get("privacy"),
                administrator=bool(item.get("administrator")) if item.get("administrator") is not None else None,
            )
        )

    return FacebookListGroupsResponse(ok=True, groups=groups)


@router.post("/probe/groups/batch", response_model=FacebookGroupProbeBatchResponse)
def probe_groups_batch(payload: FacebookGroupProbeBatchRequest, db: Session = Depends(get_db)) -> FacebookGroupProbeBatchResponse:
    token = (payload.user_access_token or "").strip()
    if not token:
        raise HTTPException(status_code=400, detail="user_access_token is required")

    ids = [str(x).strip() for x in (payload.group_ids or []) if str(x).strip()]
    ids = ids[: max(1, min(int(payload.limit or 10), 25))]
    results: list[FacebookGroupProbeResponse] = []
    for gid in ids:
        results.append(
            probe_groups(
                FacebookGroupProbeRequest(
                    user_id=payload.user_id,
                    group_id=gid,
                    user_access_token=token,
                ),
                db=db,
            )
        )

    ok = all(r.ok for r in results) if results else False
    return FacebookGroupProbeBatchResponse(ok=ok, results=results)
