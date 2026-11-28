-- Agentic AI Social Media Manager
-- Initial PostgreSQL schema (v0).

CREATE TABLE IF NOT EXISTS users (
  id SERIAL PRIMARY KEY,
  email VARCHAR(255) NOT NULL UNIQUE,
  password VARCHAR(255) NOT NULL,
  plan VARCHAR(50) NOT NULL DEFAULT 'free',
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS pages (
  id SERIAL PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  platform VARCHAR(50) NOT NULL,
  page_id VARCHAR(128) NOT NULL,
  access_token TEXT NOT NULL,
  page_name VARCHAR(255),
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_pages_user_id ON pages(user_id);
CREATE INDEX IF NOT EXISTS idx_pages_platform_page_id ON pages(platform, page_id);

CREATE TABLE IF NOT EXISTS agents (
  id SERIAL PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  page_id INTEGER NOT NULL REFERENCES pages(id) ON DELETE CASCADE,
  name VARCHAR(255) NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  personality VARCHAR(500) NOT NULL DEFAULT '',
  tone VARCHAR(255) NOT NULL DEFAULT '',
  writing_style VARCHAR(255) NOT NULL DEFAULT '',
  posting_frequency INTEGER NOT NULL DEFAULT 1,
  content_mix JSONB NOT NULL DEFAULT '{}'::jsonb,
  content_types JSONB NOT NULL DEFAULT '{}'::jsonb,
  posting_schedule JSONB NOT NULL DEFAULT '{}'::jsonb,
  hashtags_strategy VARCHAR(255) NOT NULL DEFAULT '',
  engagement_style VARCHAR(255) NOT NULL DEFAULT '',
  auto_reply_enabled BOOLEAN NOT NULL DEFAULT TRUE,
  max_replies_per_hour INTEGER NOT NULL DEFAULT 15,
  autolike_enabled BOOLEAN NOT NULL DEFAULT TRUE,
  like_comments_enabled BOOLEAN NOT NULL DEFAULT TRUE,
  max_likes_per_hour INTEGER NOT NULL DEFAULT 60,
  pin_enabled BOOLEAN NOT NULL DEFAULT FALSE,
  pin_min_like_count INTEGER NOT NULL DEFAULT 3,
  pin_top_n INTEGER NOT NULL DEFAULT 1,
  guardrails JSONB NOT NULL DEFAULT '{}'::jsonb,
  status VARCHAR(50) NOT NULL DEFAULT 'active',
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_agents_user_id ON agents(user_id);
CREATE INDEX IF NOT EXISTS idx_agents_page_id ON agents(page_id);

CREATE TABLE IF NOT EXISTS posts (
  id SERIAL PRIMARY KEY,
  agent_id INTEGER NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
  page_id INTEGER NOT NULL REFERENCES pages(id) ON DELETE CASCADE,
  content TEXT NOT NULL,
  media_url TEXT,
  media_urls JSONB NOT NULL DEFAULT '[]'::jsonb,
  publish_started_at TIMESTAMPTZ,
  generation_key VARCHAR(128) UNIQUE,
  content_type VARCHAR(50) NOT NULL DEFAULT 'text',
  platform_post_id VARCHAR(128),
  post_status VARCHAR(50) NOT NULL DEFAULT 'draft',
  approved BOOLEAN NOT NULL DEFAULT FALSE,
  approved_at TIMESTAMPTZ,
  scheduled_time TIMESTAMPTZ,
  published_time TIMESTAMPTZ,
  engagement_score DOUBLE PRECISION NOT NULL DEFAULT 0
  ,
  engagement_points INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_posts_agent_id ON posts(agent_id);
CREATE INDEX IF NOT EXISTS idx_posts_page_id ON posts(page_id);

CREATE TABLE IF NOT EXISTS comments (
  id SERIAL PRIMARY KEY,
  post_id INTEGER NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
  comment_id VARCHAR(128) NOT NULL,
  author VARCHAR(255),
  content TEXT NOT NULL,
  sentiment VARCHAR(50),
  reply_status VARCHAR(50) NOT NULL DEFAULT 'pending',
  like_count INTEGER NOT NULL DEFAULT 0,
  pinned BOOLEAN NOT NULL DEFAULT FALSE,
  suggested_reply TEXT,
  approved_reply TEXT,
  replied_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_comments_post_id ON comments(post_id);
CREATE INDEX IF NOT EXISTS idx_comments_comment_id ON comments(comment_id);

CREATE TABLE IF NOT EXISTS analytics (
  id SERIAL PRIMARY KEY,
  post_id INTEGER NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
  likes INTEGER NOT NULL DEFAULT 0,
  comments INTEGER NOT NULL DEFAULT 0,
  shares INTEGER NOT NULL DEFAULT 0,
  impressions INTEGER NOT NULL DEFAULT 0,
  engagement_rate DOUBLE PRECISION NOT NULL DEFAULT 0,
  engagement_points INTEGER NOT NULL DEFAULT 0,
  timestamp TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_analytics_post_id ON analytics(post_id);

CREATE TABLE IF NOT EXISTS media_assets (
  id SERIAL PRIMARY KEY,
  agent_id INTEGER NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
  kind VARCHAR(50) NOT NULL,
  provider VARCHAR(50) NOT NULL,
  prompt TEXT NOT NULL,
  storage_url TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_media_assets_agent_id ON media_assets(agent_id);

CREATE TABLE IF NOT EXISTS page_metrics (
  id SERIAL PRIMARY KEY,
  page_id INTEGER NOT NULL REFERENCES pages(id) ON DELETE CASCADE,
  fan_count INTEGER NOT NULL DEFAULT 0,
  timestamp TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_page_metrics_page_id ON page_metrics(page_id);

CREATE TABLE IF NOT EXISTS agent_action_logs (
  id SERIAL PRIMARY KEY,
  agent_id INTEGER NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
  action_type VARCHAR(50) NOT NULL,
  target_id TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_agent_action_logs_agent_id ON agent_action_logs(agent_id);
CREATE INDEX IF NOT EXISTS idx_agent_action_logs_type_time ON agent_action_logs(action_type, created_at);

CREATE TABLE IF NOT EXISTS topic_sources (
  id SERIAL PRIMARY KEY,
  agent_id INTEGER NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
  kind VARCHAR(50) NOT NULL,
  config JSONB NOT NULL DEFAULT '{}'::jsonb,
  enabled BOOLEAN NOT NULL DEFAULT TRUE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_topic_sources_agent_id ON topic_sources(agent_id);

CREATE TABLE IF NOT EXISTS topics (
  id SERIAL PRIMARY KEY,
  agent_id INTEGER NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
  source_id INTEGER REFERENCES topic_sources(id) ON DELETE SET NULL,
  title TEXT NOT NULL,
  url TEXT,
  published_at TIMESTAMPTZ,
  status VARCHAR(50) NOT NULL DEFAULT 'new',
  claimed_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_topics_agent_id ON topics(agent_id);
CREATE INDEX IF NOT EXISTS idx_topics_status ON topics(status);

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

CREATE INDEX IF NOT EXISTS idx_drafts_agent_id ON drafts(agent_id);
CREATE INDEX IF NOT EXISTS idx_drafts_status ON drafts(status);

CREATE TABLE IF NOT EXISTS draft_variants (
  id SERIAL PRIMARY KEY,
  draft_id INTEGER NOT NULL REFERENCES drafts(id) ON DELETE CASCADE,
  variant_index INTEGER NOT NULL DEFAULT 0,
  content TEXT NOT NULL,
  media_url TEXT,
  media_kind VARCHAR(50),
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_draft_variants_draft_id ON draft_variants(draft_id);

-- Authentication uses hashed opaque session tokens; passwords are set by the owner CLI.
CREATE TABLE IF NOT EXISTS auth_sessions (
  token_hash VARCHAR(64) PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  expires_at TIMESTAMPTZ NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_auth_sessions_user_id ON auth_sessions(user_id);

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
CREATE INDEX IF NOT EXISTS idx_engagement_tasks_user_id ON engagement_tasks(user_id);
CREATE INDEX IF NOT EXISTS idx_engagement_tasks_agent_id ON engagement_tasks(agent_id);
CREATE INDEX IF NOT EXISTS idx_engagement_tasks_status ON engagement_tasks(status);
