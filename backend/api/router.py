from __future__ import annotations

from fastapi import APIRouter, Depends
from backend.security.auth import require_user, require_admin

from backend.api.routes.health import router as health_router
from backend.api.routes.pages import router as pages_router
from backend.api.routes.agents import router as agents_router
from backend.api.routes.posts import router as posts_router
from backend.api.routes.posts_list import router as posts_list_router
from backend.api.routes.content import router as content_router
from backend.api.routes.images import router as images_router
from backend.api.routes.media import router as media_router
from backend.api.routes.scheduler import router as scheduler_router
from backend.api.routes.comments import router as comments_router
from backend.api.routes.engagement import router as engagement_router
from backend.api.routes.analytics import router as analytics_router
from backend.api.routes.dashboard import router as dashboard_router
from backend.api.routes.orchestrator import router as orchestrator_router
from backend.api.routes.topics import router as topics_router
from backend.api.routes.drafts import router as drafts_router
from backend.api.routes.browser import router as browser_router
from backend.api.routes.vision import router as vision_router
from backend.api.routes.video import router as video_router
from backend.api.routes.stability import router as stability_router
from backend.api.routes.facebook_probe import router as facebook_probe_router
from backend.api.routes.account import router as account_router
from backend.api.routes.jobs import router as jobs_router
from backend.api.routes.operations import router as operations_router
from backend.api.routes.private_media import router as private_media_router
from backend.security.quotas import guard_legacy_generation

api_router = APIRouter(dependencies=[Depends(require_user)])
api_router.include_router(account_router, prefix="/account", tags=["account"])
api_router.include_router(jobs_router, prefix="/jobs", tags=["jobs"])
api_router.include_router(operations_router, prefix="/operations", tags=["operations"])
api_router.include_router(private_media_router, prefix="/media-files", tags=["private media"])

api_router.include_router(pages_router, prefix="/pages", tags=["pages"])
api_router.include_router(agents_router, prefix="/agents", tags=["agents"])
api_router.include_router(posts_router, prefix="/posts", tags=["posts"])
api_router.include_router(posts_list_router, prefix="/posts", tags=["posts"])
api_router.include_router(content_router, prefix="/content", tags=["content"])
api_router.include_router(images_router, prefix="/images", tags=["images"], dependencies=[Depends(guard_legacy_generation)])
api_router.include_router(media_router, prefix="/media", tags=["media"])
api_router.include_router(scheduler_router, prefix="/scheduler", tags=["scheduler"])
api_router.include_router(comments_router, prefix="/comments", tags=["comments"])
api_router.include_router(engagement_router, prefix="/engagement", tags=["engagement"])
api_router.include_router(analytics_router, prefix="/analytics", tags=["analytics"])
api_router.include_router(dashboard_router, prefix="/dashboard", tags=["dashboard"])
api_router.include_router(orchestrator_router, prefix="/orchestrator", tags=["orchestrator"])
api_router.include_router(topics_router, prefix="/topics", tags=["topics"])
api_router.include_router(drafts_router, prefix="/drafts", tags=["drafts"])
api_router.include_router(browser_router, prefix="/browser", tags=["browser"], dependencies=[Depends(guard_legacy_generation)])
api_router.include_router(vision_router, prefix="/vision", tags=["vision"], dependencies=[Depends(guard_legacy_generation)])
api_router.include_router(video_router, prefix="/video", tags=["video"], dependencies=[Depends(require_admin), Depends(guard_legacy_generation)])
api_router.include_router(stability_router, prefix="/stability", tags=["stability"], dependencies=[Depends(require_admin), Depends(guard_legacy_generation)])
api_router.include_router(facebook_probe_router, prefix="/facebook", tags=["facebook"])
