THIS FILE CONTAINS PROJECT-WIDE INSTRUCTIONS FOR ALL CODING AGENTS.
ALWAYS READ AND FOLLOW AGENTS.MD BEFORE IMPLEMENTING ANY FEATURE. 

PROJECT NAME
Agentic AI Social Media Manager

GOAL
Build a multi-agent AI system that autonomously manages social media pages.
The system generates content, publishes posts, interacts with users, and provides analytics dashboards.

The platform must support multiple AI agents running simultaneously, each managing one or more social media pages.

Initial platform integration:
Facebook using the Facebook MCP server and Facebook Graph API.

Future platforms:
Instagram
Twitter/X
TikTok
LinkedIn

The system must run continuously (24/7) and allow the user to monitor everything from a web dashboard.


SYSTEM ARCHITECTURE

Backend
Python
FastAPI

Agent Framework
LangGraph or similar agent orchestration system

Task Queue
Celery + Redis

Database
PostgreSQL

Frontend
Next.js
React
TailwindCSS

Media Storage
S3 compatible storage

AI Providers
OpenAI GPT for text generation
Stable Diffusion or DALL·E for images


PROJECT FOLDER STRUCTURE

/backend
    /api
    /agents
    /content_engine
    /engagement
    /scheduler
    /analytics
    /integrations
    /workers
    /models

/frontend
    /dashboard
    /agents
    /analytics
    /comments
    /scheduler

/database
    schema.sql

/config
    settings.py


CORE PLATFORM CONCEPT

The system runs AI agents.

Each agent acts like a social media manager with its own:

personality
writing style
posting strategy
content mix
engagement strategy

Agents manage pages automatically.


AGENT CONFIGURATION MODEL

Each agent must include:

agent_id
name
description
personality
tone
writing_style
posting_frequency
content_mix
hashtags_strategy
engagement_style
status

Example agent:

name: CryptoAlpha
personality: bold sarcastic funny
tone: viral short engaging
posting_frequency: 4 posts per day
content_mix:
    memes: 40%
    educational: 30%
    news: 20%
    community: 10%


AGENT WORKFLOW LOOP

Agents run continuously.

Loop:

generate content
generate media
schedule post
publish post
monitor comments
reply to comments
collect analytics
optimize strategy


FACEBOOK INTEGRATION

Use the Facebook MCP server to interact with the Facebook Graph API.

Capabilities required:

create post
create image post
schedule post
reply to comment
get page posts
get comments
delete post
hide comment
get analytics

Required functions:

post_to_facebook
post_image_to_facebook
schedule_post
reply_to_comment
get_page_posts
get_post_comments
get_post_impressions
get_post_reactions
get_page_fan_count


CONTENT GENERATION ENGINE

Responsible for generating posts.

Capabilities:

generate text posts
generate captions
generate hashtags
generate meme captions
generate educational posts
generate community engagement posts

Post formats:

text post
image post
meme
quote image
carousel
short video script
question post
poll post


MEDIA GENERATION ENGINE

The system should generate images for posts.

Image types:

quote image
meme
infographic
carousel slide
text-style image (twitter style)

Workflow:

generate prompt
generate image
store image
attach to post


POST SCHEDULER

Responsible for publishing posts automatically.

Capabilities:

publish posts immediately
schedule posts
manage posting calendar

Supported schedules:

1 post per day
3 posts per day
6 posts per day
custom schedule

Scheduler runs as a background worker.


COMMENT INTELLIGENCE ENGINE

The system monitors and responds to comments.

Pipeline:

fetch comments
classify sentiment
generate reply
publish reply

Comment categories:

positive
question
criticism
spam

AI replies should be:

friendly
engaging
context aware


ENGAGEMENT ENGINE

Encourages audience interaction.

Strategies:

ask questions in posts
reply quickly to comments
highlight top comments
encourage discussions


ANALYTICS ENGINE

Collect performance metrics.

Track:

followers growth
likes
comments
shares
impressions
engagement rate

Store metrics in database.

Provide aggregated analytics for dashboard.


MULTI AGENT ORCHESTRATOR

The system must support multiple agents simultaneously.

Each agent runs independently.

Example:

Agent 1 manages Crypto page
Agent 2 manages Fitness page
Agent 3 manages Meme page


WEB DASHBOARD

Create a web interface where the user can monitor the system.

Pages required:

Dashboard
Agents Manager
Page Connections
Content Studio
Comments Center
Analytics
Scheduler


DASHBOARD VIEW

Display:

connected pages
active agents
posts published today
comments replied
follower growth chart


AGENT BUILDER UI

Allow users to create agents.

Fields:

Agent Name
Page Connected
Personality
Tone
Posting Frequency
Content Mix
Auto Reply Enabled


PAGE CONNECTION

Allow connecting social media pages.

Required fields:

platform
page_id
access_token


CONTENT STUDIO

Allows reviewing generated posts before publishing.

Capabilities:

edit content
regenerate post
schedule post
publish immediately


COMMENTS CENTER

Central place to monitor comments.

Features:

view comments
see AI reply suggestion
approve or edit replies


ANALYTICS PAGE

Charts required:

follower growth
engagement rate
top posts
post impressions


BACKGROUND WORKERS

The system must run background workers.

Workers:

content_generator_worker
post_scheduler_worker
comment_monitor_worker
analytics_collector_worker


DATABASE TABLES

Users
Pages
Agents
Posts
Comments
Analytics


DEPLOYMENT

System must run in Docker containers.

Required services:

backend API
worker nodes
Redis
PostgreSQL
frontend


SECURITY

Store access tokens securely.

Encrypt sensitive data.

Rate limit API calls.


FUTURE FEATURES

Add support for additional platforms:

Instagram
Twitter/X
TikTok
LinkedIn

Add advanced features:

trend detection
competitor analysis
viral content prediction
automatic meme generator
content performance optimization