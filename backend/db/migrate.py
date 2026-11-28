from __future__ import annotations

from sqlalchemy import text

from backend.db.session import engine
from backend.db.private_accounts_migration import upgrade, record_versions


def run_migrations() -> None:
    """
    Lightweight idempotent migrations for the MVP.

    This avoids "schema drift" when using persisted Postgres volumes and keeps the platform
    in a runnable state without requiring a full Alembic setup yet.
    """

    from backend.models.base import Base
    import backend.models  # noqa: F401
    from backend.models import draft, draft_variant, engagement_task, agent_action_log  # noqa: F401

    # SQLite dev mode: use SQLAlchemy to create missing tables.
    if engine.dialect.name == "sqlite":
        from backend.models.base import Base

        # Ensure models are imported so metadata is complete.
        from backend.models.agent import Agent  # noqa: F401
        from backend.models.analytics import Analytics  # noqa: F401
        from backend.models.comment import Comment  # noqa: F401
        from backend.models.page import Page  # noqa: F401
        from backend.models.post import Post  # noqa: F401
        from backend.models.user import User  # noqa: F401
        from backend.models.media_asset import MediaAsset  # noqa: F401
        from backend.models.page_metric import PageMetric  # noqa: F401
        from backend.models.topic_source import TopicSource  # noqa: F401
        from backend.models.topic import Topic  # noqa: F401
        from backend.models.draft import Draft  # noqa: F401
        from backend.models.draft_variant import DraftVariant  # noqa: F401
        from backend.models.agent_action_log import AgentActionLog  # noqa: F401
        from backend.models.engagement_task import EngagementTask  # noqa: F401

        Base.metadata.create_all(bind=engine)

        # SQLite note: create_all does not add new columns to existing tables.
        # For MVP dev mode we apply a small set of additive ALTER TABLE migrations here.
        def _sqlite_column_names(conn, table: str) -> set[str]:
            rows = conn.execute(text(f"PRAGMA table_info({table})")).fetchall()
            # PRAGMA table_info returns: (cid, name, type, notnull, dflt_value, pk)
            return {str(r[1]) for r in rows}

        def _sqlite_add_column_if_missing(conn, table: str, col: str, col_ddl: str) -> None:
            cols = _sqlite_column_names(conn, table)
            if col in cols:
                return
            conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {col} {col_ddl}"))

        with engine.begin() as conn:
            upgrade(conn)
            _sqlite_add_column_if_missing(conn, "topics", "claimed_at", "TIMESTAMP")

            # comments
            _sqlite_add_column_if_missing(conn, "comments", "replied_at", "TIMESTAMP")
            _sqlite_add_column_if_missing(conn, "comments", "platform_reply_id", "TEXT")
            _sqlite_add_column_if_missing(conn, "comments", "parent_comment_id", "TEXT")

            # posts approval fields
            _sqlite_add_column_if_missing(conn, "posts", "approved", "INTEGER NOT NULL DEFAULT 0")
            _sqlite_add_column_if_missing(conn, "posts", "approved_at", "TIMESTAMP")
            _sqlite_add_column_if_missing(conn, "posts", "error_message", "TEXT")
            _sqlite_add_column_if_missing(conn, "posts", "media_urls", "TEXT NOT NULL DEFAULT '[]'")
            _sqlite_add_column_if_missing(conn, "posts", "publish_started_at", "TIMESTAMP")
            _sqlite_add_column_if_missing(conn, "posts", "generation_key", "VARCHAR(128)")
            conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS uq_posts_generation_key ON posts(generation_key)"))
            conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS uq_posts_platform_post_id ON posts(platform_post_id)"))

            # agents guardrails + limits
            _sqlite_add_column_if_missing(conn, "agents", "guardrails", "TEXT NOT NULL DEFAULT '{}'")
            _sqlite_add_column_if_missing(conn, "agents", "template_mix", "TEXT NOT NULL DEFAULT '{}'")
            _sqlite_add_column_if_missing(conn, "agents", "quote_template_mix", "TEXT NOT NULL DEFAULT '{}'")
            _sqlite_add_column_if_missing(conn, "agents", "permanent_hashtags", "TEXT NOT NULL DEFAULT '[]'")
            _sqlite_add_column_if_missing(conn, "agents", "hashtag_bank", "TEXT NOT NULL DEFAULT '[]'")
            _sqlite_add_column_if_missing(conn, "agents", "hashtags_per_post", "INTEGER NOT NULL DEFAULT 4")
            _sqlite_add_column_if_missing(conn, "agents", "max_replies_per_hour", "INTEGER NOT NULL DEFAULT 15")
            _sqlite_add_column_if_missing(conn, "agents", "autolike_enabled", "INTEGER NOT NULL DEFAULT 1")
            _sqlite_add_column_if_missing(conn, "agents", "like_comments_enabled", "INTEGER NOT NULL DEFAULT 1")
            _sqlite_add_column_if_missing(conn, "agents", "max_likes_per_hour", "INTEGER NOT NULL DEFAULT 60")
            _sqlite_add_column_if_missing(conn, "agents", "pin_enabled", "INTEGER NOT NULL DEFAULT 0")
            _sqlite_add_column_if_missing(conn, "agents", "pin_min_like_count", "INTEGER NOT NULL DEFAULT 3")
            _sqlite_add_column_if_missing(conn, "agents", "pin_top_n", "INTEGER NOT NULL DEFAULT 1")
            _sqlite_add_column_if_missing(conn, "agents", "instructions", "TEXT NOT NULL DEFAULT ''")
            # Stories
            _sqlite_add_column_if_missing(conn, "agents", "story_enabled", "INTEGER NOT NULL DEFAULT 0")
            _sqlite_add_column_if_missing(conn, "agents", "story_share_all_posts", "INTEGER NOT NULL DEFAULT 0")
            _sqlite_add_column_if_missing(conn, "agents", "story_delay_seconds", "INTEGER NOT NULL DEFAULT 20")
            _sqlite_add_column_if_missing(conn, "agents", "story_template", "TEXT NOT NULL DEFAULT 'twitter_dark'")
            # Recently used headlines cache
            _sqlite_add_column_if_missing(conn, "agents", "recent_headlines", "TEXT NOT NULL DEFAULT '[]'")
            _sqlite_add_column_if_missing(conn, "agents", "recent_headlines_days", "INTEGER NOT NULL DEFAULT 10")

            # Avoid duplicate page connections (best-effort; may fail if duplicates already exist)
            try:
                conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS uq_pages_user_platform_page_id ON pages(user_id, platform, page_id)"))
            except Exception:
                pass

            # Safety: never allow empty-content posts to be enqueued/published.
            try:
                conn.execute(
                    text(
                        "UPDATE posts SET post_status='failed' "
                        "WHERE (content IS NULL OR TRIM(content)='') AND post_status IN ('queued','scheduled')"
                    )
                )
            except Exception:
                pass

            record_versions(conn)
        return

    stmts: list[str] = [
        "ALTER TABLE topics ADD COLUMN IF NOT EXISTS claimed_at TIMESTAMPTZ;",
        # Pages: avoid duplicate connections per user/platform/page_id
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_pages_user_platform_page_id ON pages(user_id, platform, page_id);",
        # Agents guardrails
        "ALTER TABLE agents ADD COLUMN IF NOT EXISTS guardrails JSONB NOT NULL DEFAULT '{}'::jsonb;",
        "ALTER TABLE agents ADD COLUMN IF NOT EXISTS template_mix JSONB NOT NULL DEFAULT '{}'::jsonb;",
        "ALTER TABLE agents ADD COLUMN IF NOT EXISTS quote_template_mix JSONB NOT NULL DEFAULT '{}'::jsonb;",
        "ALTER TABLE agents ADD COLUMN IF NOT EXISTS permanent_hashtags JSONB NOT NULL DEFAULT '[]'::jsonb;",
        "ALTER TABLE agents ADD COLUMN IF NOT EXISTS hashtag_bank JSONB NOT NULL DEFAULT '[]'::jsonb;",
        "ALTER TABLE agents ADD COLUMN IF NOT EXISTS hashtags_per_post INTEGER NOT NULL DEFAULT 4;",
        "ALTER TABLE agents ADD COLUMN IF NOT EXISTS max_replies_per_hour INTEGER NOT NULL DEFAULT 15;",
        "ALTER TABLE agents ADD COLUMN IF NOT EXISTS autolike_enabled BOOLEAN NOT NULL DEFAULT TRUE;",
        "ALTER TABLE agents ADD COLUMN IF NOT EXISTS like_comments_enabled BOOLEAN NOT NULL DEFAULT TRUE;",
        "ALTER TABLE agents ADD COLUMN IF NOT EXISTS max_likes_per_hour INTEGER NOT NULL DEFAULT 60;",
        "ALTER TABLE agents ADD COLUMN IF NOT EXISTS pin_enabled BOOLEAN NOT NULL DEFAULT FALSE;",
        "ALTER TABLE agents ADD COLUMN IF NOT EXISTS pin_min_like_count INTEGER NOT NULL DEFAULT 3;",
        "ALTER TABLE agents ADD COLUMN IF NOT EXISTS pin_top_n INTEGER NOT NULL DEFAULT 1;",
        "ALTER TABLE agents ADD COLUMN IF NOT EXISTS instructions TEXT NOT NULL DEFAULT '';",
        # Stories
        "ALTER TABLE agents ADD COLUMN IF NOT EXISTS story_enabled BOOLEAN NOT NULL DEFAULT FALSE;",
        "ALTER TABLE agents ADD COLUMN IF NOT EXISTS story_share_all_posts BOOLEAN NOT NULL DEFAULT FALSE;",
        "ALTER TABLE agents ADD COLUMN IF NOT EXISTS story_delay_seconds INTEGER NOT NULL DEFAULT 20;",
        "ALTER TABLE agents ADD COLUMN IF NOT EXISTS story_template VARCHAR(50) NOT NULL DEFAULT 'twitter_dark';",
        # Recently used headlines cache
        "ALTER TABLE agents ADD COLUMN IF NOT EXISTS recent_headlines JSONB NOT NULL DEFAULT '[]'::jsonb;",
        "ALTER TABLE agents ADD COLUMN IF NOT EXISTS recent_headlines_days INTEGER NOT NULL DEFAULT 10;",
        # Posts approval fields
        "ALTER TABLE posts ADD COLUMN IF NOT EXISTS approved BOOLEAN NOT NULL DEFAULT FALSE;",
        "ALTER TABLE posts ADD COLUMN IF NOT EXISTS approved_at TIMESTAMPTZ;",
        "ALTER TABLE posts ADD COLUMN IF NOT EXISTS error_message TEXT;",
        "ALTER TABLE posts ADD COLUMN IF NOT EXISTS media_urls JSONB NOT NULL DEFAULT '[]'::jsonb;",
        "ALTER TABLE posts ADD COLUMN IF NOT EXISTS publish_started_at TIMESTAMPTZ;",
        "ALTER TABLE posts ADD COLUMN IF NOT EXISTS generation_key VARCHAR(128);",
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_posts_generation_key ON posts(generation_key);",
        # Prevent duplicate platform post id mapping (best-effort; allows multiple NULLs).
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_posts_platform_post_id ON posts(platform_post_id);",
        # Comment reply timestamp
        "ALTER TABLE comments ADD COLUMN IF NOT EXISTS replied_at TIMESTAMPTZ;",
        # Store platform reply id so we can delete/repost replies from the dashboard
        "ALTER TABLE comments ADD COLUMN IF NOT EXISTS platform_reply_id TEXT;",
        # Track comment threads (replies to comments)
        "ALTER TABLE comments ADD COLUMN IF NOT EXISTS parent_comment_id TEXT;",
        # Agent action logs (rate limiting for replies/likes)
        """
        CREATE TABLE IF NOT EXISTS agent_action_logs (
          id SERIAL PRIMARY KEY,
          agent_id INTEGER NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
          action_type VARCHAR(50) NOT NULL,
          target_id TEXT,
          created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        """,
        "CREATE INDEX IF NOT EXISTS idx_agent_action_logs_agent_id ON agent_action_logs(agent_id);",
        "CREATE INDEX IF NOT EXISTS idx_agent_action_logs_type_time ON agent_action_logs(action_type, created_at);",
        # Media assets (images, screenshots, videos)
        """
        CREATE TABLE IF NOT EXISTS media_assets (
          id SERIAL PRIMARY KEY,
          agent_id INTEGER NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
          kind VARCHAR(50) NOT NULL,
          provider VARCHAR(50) NOT NULL,
          prompt TEXT NOT NULL,
          storage_url TEXT,
          created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        """,
        "CREATE INDEX IF NOT EXISTS idx_media_assets_agent_id ON media_assets(agent_id);",
        # Topic sources + topics
        """
        CREATE TABLE IF NOT EXISTS topic_sources (
          id SERIAL PRIMARY KEY,
          agent_id INTEGER NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
          kind VARCHAR(50) NOT NULL,
          config JSONB NOT NULL DEFAULT '{}'::jsonb,
          enabled BOOLEAN NOT NULL DEFAULT TRUE,
          created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        """,
        "CREATE INDEX IF NOT EXISTS idx_topic_sources_agent_id ON topic_sources(agent_id);",
        """
        CREATE TABLE IF NOT EXISTS topics (
          id SERIAL PRIMARY KEY,
          agent_id INTEGER NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
          source_id INTEGER REFERENCES topic_sources(id) ON DELETE SET NULL,
          title TEXT NOT NULL,
          url TEXT,
          published_at TIMESTAMPTZ,
          status VARCHAR(50) NOT NULL DEFAULT 'new',
          created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        """,
        "CREATE INDEX IF NOT EXISTS idx_topics_agent_id ON topics(agent_id);",
        "CREATE INDEX IF NOT EXISTS idx_topics_status ON topics(status);",
        # Drafts + variants (approval workflow)
        """
        CREATE TABLE IF NOT EXISTS drafts (
          id SERIAL PRIMARY KEY,
          agent_id INTEGER NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
          page_id INTEGER NOT NULL REFERENCES pages(id) ON DELETE CASCADE,
          topic TEXT NOT NULL,
          content_type VARCHAR(50) NOT NULL DEFAULT 'text_post',
          status VARCHAR(50) NOT NULL DEFAULT 'pending',
          guardrails_report JSONB NOT NULL DEFAULT '{}'::jsonb,
          created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        """,
        "CREATE INDEX IF NOT EXISTS idx_drafts_agent_id ON drafts(agent_id);",
        "CREATE INDEX IF NOT EXISTS idx_drafts_status ON drafts(status);",
        """
        CREATE TABLE IF NOT EXISTS draft_variants (
          id SERIAL PRIMARY KEY,
          draft_id INTEGER NOT NULL REFERENCES drafts(id) ON DELETE CASCADE,
          variant_index INTEGER NOT NULL DEFAULT 0,
          content TEXT NOT NULL,
          media_url TEXT,
          media_kind VARCHAR(50),
          created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        """,
        "CREATE INDEX IF NOT EXISTS idx_draft_variants_draft_id ON draft_variants(draft_id);",
        # Engagement queue (human-in-the-loop)
        """
        CREATE TABLE IF NOT EXISTS engagement_tasks (
          id SERIAL PRIMARY KEY,
          user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          agent_id INTEGER NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
          platform VARCHAR(50) NOT NULL DEFAULT 'facebook',
          action_type VARCHAR(50) NOT NULL,
          target_url TEXT NOT NULL,
          target_label VARCHAR(255),
          status VARCHAR(50) NOT NULL DEFAULT 'proposed',
          suggested_text TEXT,
          approved_text TEXT,
          scheduled_at TIMESTAMPTZ,
          approved_at TIMESTAMPTZ,
          completed_at TIMESTAMPTZ,
          created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        """,
        "CREATE INDEX IF NOT EXISTS idx_engagement_tasks_agent_id ON engagement_tasks(agent_id);",
        "CREATE INDEX IF NOT EXISTS idx_engagement_tasks_user_id ON engagement_tasks(user_id);",
        "CREATE INDEX IF NOT EXISTS idx_engagement_tasks_status ON engagement_tasks(status);",
    ]

    with engine.begin() as conn:
        # Serialize schema upgrades, including first-run create_all, across deployment runners.
        conn.execute(text("SELECT pg_advisory_xact_lock(1942194107)"))
        Base.metadata.create_all(bind=conn)
        upgrade(conn)
        for stmt in stmts:
            conn.execute(text(stmt))

        # Safety: never allow empty-content posts to be enqueued/published.
        try:
            conn.execute(
                text(
                    "UPDATE posts SET post_status='failed' "
                    "WHERE (content IS NULL OR BTRIM(content)='') AND post_status IN ('queued','scheduled');"
                )
            )
        except Exception:
            pass
        record_versions(conn)



if __name__ == "__main__":
    run_migrations()
