import requests
from typing import Any, Optional
from config import GRAPH_API_BASE_URL, PAGE_ID, PAGE_ACCESS_TOKEN


class FacebookAPI:
    def __init__(self) -> None:
        # Reuse TCP connections across calls.
        self._session = requests.Session()

    # Generic Graph API request method
    def _request(
        self,
        method: str,
        endpoint: str,
        params: dict[str, Any],
        json: Optional[dict[str, Any]] = None,
        *,
        timeout_s: float = 30.0,
    ) -> dict[str, Any]:
        if not PAGE_ACCESS_TOKEN:
            return {"ok": False, "error": {"message": "Missing FACEBOOK_ACCESS_TOKEN in environment (.env)."}}

        url = f"{GRAPH_API_BASE_URL}/{endpoint}"
        req_params = dict(params)
        req_params["access_token"] = PAGE_ACCESS_TOKEN

        try:
            response = self._session.request(method, url, params=req_params, json=json, timeout=timeout_s, allow_redirects=False)
        except requests.RequestException:
            # A timeout can happen after Graph accepted a write. Preserve that
            # uncertainty across MCP without returning a URL containing tokens.
            return {"ok": False, "ambiguous": method.upper() not in {"GET", "HEAD"},
                    "error": {"message": "Network error calling Facebook Graph API."}}

        try:
            data = response.json()
        except ValueError:
            data = None

        provider_error = data.get("error") if isinstance(data, dict) else None
        if not 200 <= response.status_code < 300 or not isinstance(data, dict) or provider_error:
            # Preserve structured rejection evidence without forwarding raw
            # provider payloads or URLs that may contain credentials.
            error: dict[str, Any] = {"message": "Facebook Graph rejected the request."}
            if isinstance(provider_error, dict):
                for field in ("code", "error_subcode"):
                    value = provider_error.get(field)
                    if isinstance(value, int) and not isinstance(value, bool):
                        error[field] = value
            invalid_success = 200 <= response.status_code < 300 and not isinstance(data, dict)
            return {
                "ok": False,
                "status_code": response.status_code,
                "ambiguous": (response.status_code >= 500 or invalid_success)
                and method.upper() not in {"GET", "HEAD"},
                "error": error,
            }

        # Preserve the original response shape for successful calls.
        return data

    def post_message(self, message: str) -> dict[str, Any]:
        if not PAGE_ID:
            return {"ok": False, "error": {"message": "Missing FACEBOOK_PAGE_ID in environment (.env)."}}
        return self._request("POST", f"{PAGE_ID}/feed", {"message": message})

    def reply_to_comment(self, comment_id: str, message: str) -> dict[str, Any]:
        return self._request("POST", f"{comment_id}/comments", {"message": message})

    def get_posts(self) -> dict[str, Any]:
        if not PAGE_ID:
            return {"ok": False, "error": {"message": "Missing FACEBOOK_PAGE_ID in environment (.env)."}}
        return self._request("GET", f"{PAGE_ID}/posts", {"fields": "id,message,created_time"})

    def get_comments(self, post_id: str) -> dict[str, Any]: 
        # Include one level of replies, and parent pointers so the app can follow threads.
        fields = (
            "id,message,from{id,name},created_time,like_count,parent{id},"
            "comments.limit(50){id,message,from{id,name},created_time,like_count,parent{id}}"
        )
        return self._request("GET", f"{post_id}/comments", {"fields": fields}) 

    def get_comment_count(self, post_id: str) -> int | dict[str, Any]:
        data = self._request("GET", post_id, {"fields": "comments.limit(0).summary(true)"})
        if data.get("ok") is False or data.get("error"):
            return data
        return int(data.get("comments", {}).get("summary", {}).get("total_count", 0))

    def delete_post(self, post_id: str) -> dict[str, Any]:
        return self._request("DELETE", f"{post_id}", {})

    def delete_comment(self, comment_id: str) -> dict[str, Any]:
        return self._request("DELETE", f"{comment_id}", {})

    def hide_comment(self, comment_id: str) -> dict[str, Any]:
        """Hide a comment from the Page."""
        return self._request("POST", f"{comment_id}", {"is_hidden": True})

    def unhide_comment(self, comment_id: str) -> dict[str, Any]:
        """Unhide a previously hidden comment."""
        return self._request("POST", f"{comment_id}", {"is_hidden": False})

    def get_insights(self, post_id: str, metric: str, period: str = "lifetime") -> dict[str, Any]:
        return self._request("GET", f"{post_id}/insights", {"metric": metric, "period": period})

    def get_bulk_insights(self, post_id: str, metrics: list[str], period: str = "lifetime") -> dict[str, Any]:
        metric_str = ",".join(metrics)
        return self.get_insights(post_id, metric_str, period)

    def post_image_to_facebook(self, image_url: str, caption: str) -> dict[str, Any]:
        if not PAGE_ID:
            return {"ok": False, "error": {"message": "Missing FACEBOOK_PAGE_ID in environment (.env)."}}
        params = {
            "url": image_url,
            "caption": caption
        }
        return self._request("POST", f"{PAGE_ID}/photos", params)
    
    def send_dm_to_user(self, user_id: str, message: str) -> dict[str, Any]:
        payload = {
            "recipient": {"id": user_id},
            "message": {"text": message},
            "messaging_type": "RESPONSE"
        }
        return self._request("POST", "me/messages", {}, json=payload)
    
    def update_post(self, post_id: str, new_message: str) -> dict[str, Any]:
        return self._request("POST", f"{post_id}", {"message": new_message})

    def schedule_post(self, message: str, publish_time: int) -> dict[str, Any]:
        if not PAGE_ID:
            return {"ok": False, "error": {"message": "Missing FACEBOOK_PAGE_ID in environment (.env)."}}
        params = {
            "message": message,
            "published": False,
            "scheduled_publish_time": publish_time,
        }
        return self._request("POST", f"{PAGE_ID}/feed", params)

    def get_page_fan_count(self) -> int | dict[str, Any]:
        if not PAGE_ID:
            return {"ok": False, "error": {"message": "Facebook Page ID is missing"}}
        data = self._request("GET", f"{PAGE_ID}", {"fields": "fan_count"})
        if data.get("ok") is False or data.get("error"):
            return data
        return data.get("fan_count", {"ok": False, "error": {"message": "Page likes were unavailable"}})

    def get_page_audience_counts(self) -> dict[str, Any]:
        if not PAGE_ID:
            return {"ok": False, "error": {"message": "Facebook Page ID is missing"}}
        return self._request("GET", PAGE_ID, {"fields": "fan_count,followers_count"})

    def get_post_share_count(self, post_id: str) -> int | dict[str, Any]:
        data = self._request("GET", f"{post_id}", {"fields": "shares"})
        if data.get("ok") is False or data.get("error"):
            return data
        return data.get("shares", {}).get("count", 0)

    def like_object(self, object_id: str) -> dict[str, Any]:
        """Like a post or comment (object) as the Page."""
        return self._request("POST", f"{object_id}/likes", {})

    def unlike_object(self, object_id: str) -> dict[str, Any]:
        """Remove like from a post or comment (object) as the Page."""
        return self._request("DELETE", f"{object_id}/likes", {})
