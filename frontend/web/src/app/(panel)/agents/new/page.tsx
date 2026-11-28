"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";

import { TopBar } from "@/components/TopBar";
import { apiGetJson, apiPostJson } from "@/lib/api";

type PageConn = {
  id: number;
  platform: string;
  page_id: string;
  page_name?: string | null;
};

type AgentTemplate = {
  id: number;
  name: string;
  description: string;
  personality: string;
  tone: string;
  writing_style: string;
  instructions?: string | null;
  posting_frequency: number;
  content_mix: Record<string, unknown>;
  posting_schedule: Record<string, unknown>;
  hashtags_strategy: string;
  permanent_hashtags: string[];
  hashtag_bank: string[];
  hashtags_per_post: number;
  engagement_style: string;
  auto_reply_enabled: boolean;
  max_replies_per_hour: number;
  autolike_enabled: boolean;
  like_comments_enabled: boolean;
  max_likes_per_hour: number;
  pin_enabled: boolean;
  pin_min_like_count: number;
  pin_top_n: number;
  guardrails: Record<string, unknown>;
  quote_template_mix?: Record<string, unknown>;
  story_enabled?: boolean;
  story_share_all_posts?: boolean;
  story_delay_seconds?: number;
  story_template?: string;
  recent_headlines_days?: number;
};

export default function NewAgentPage() {
  const router = useRouter();
  const userId = Number(process.env.NEXT_PUBLIC_DEMO_USER_ID || 1);

  const [pages, setPages] = useState<PageConn[]>([]);
  const [loadingPages, setLoadingPages] = useState(true);
  const [templates, setTemplates] = useState<AgentTemplate[]>([]);
  const [templateId, setTemplateId] = useState<string>("");

  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [pageInternalId, setPageInternalId] = useState<string>("");
  const [personality, setPersonality] = useState("bold funny sarcastic");
  const [tone, setTone] = useState("short viral engaging");
  const [writingStyle, setWritingStyle] = useState("punchy, clear, direct");
  const [instructions, setInstructions] = useState(
    "Write like a real person running the page day-to-day. Be natural and varied. No corporate tone. Avoid engagement-bait cliches (comment below / let me know / thoughts?). Keep it skimmable. Replies: match the comment vibe and don't sound like a bot.",
  );
  const [postingFrequency, setPostingFrequency] = useState<number>(3);
  const [autoReplyEnabled, setAutoReplyEnabled] = useState(true);
  const [maxRepliesPerHour, setMaxRepliesPerHour] = useState<number>(15);
  const [autolikeEnabled, setAutolikeEnabled] = useState(true);
  const [likeCommentsEnabled, setLikeCommentsEnabled] = useState(true);
  const [maxLikesPerHour, setMaxLikesPerHour] = useState<number>(60);
  const [pinEnabled, setPinEnabled] = useState(false);
  const [pinMinLikeCount, setPinMinLikeCount] = useState<number>(3);
  const [pinTopN, setPinTopN] = useState<number>(1);
  const [previewMode, setPreviewMode] = useState(true);
  const [forbiddenWords, setForbiddenWords] = useState("");
  const [allowDomains, setAllowDomains] = useState("");
  const [rssUrl, setRssUrl] = useState("");
  const [seedTopicsText, setSeedTopicsText] = useState("");

  const [mixMeme, setMixMeme] = useState(40);
  const [mixEducational, setMixEducational] = useState(30);
  const [mixNews, setMixNews] = useState(20);
  const [mixCommunity, setMixCommunity] = useState(10);
  const [mixStory, setMixStory] = useState(0);

  // Feed text posts are always text-only. Twitter Light/Dark are image templates (quote/image + story snapshot).

  const quoteTemplates = [
    { id: "quote_1_black_serif_big", label: "1. Black serif (big)" },
    { id: "quote_2_white_minimal_left", label: "2. White minimal (left)" },
    { id: "quote_3_photo_bold_center", label: "3. Photo dark (center bold)" },
    { id: "quote_4_photo_bottom_center", label: "4. Photo dark (bottom)" },
    { id: "quote_5_paper_angle", label: "5. Paper angle" },
    { id: "quote_6_sunset_serif", label: "6. Sunset serif" },
    { id: "quote_7_handdrawn", label: "7. Handwritten" },
    { id: "quote_8_black_center", label: "8. Black center" },
    { id: "quote_9_white_center", label: "9. White center" },
    { id: "twitter_light", label: "Twitter card (light)" },
    { id: "twitter_dark", label: "Twitter card (dark)" },
  ];
  const [quoteEnabled, setQuoteEnabled] = useState<Record<string, boolean>>(
    Object.fromEntries(quoteTemplates.map((t) => [t.id, true])),
  );

  const [hashtagsStrategy, setHashtagsStrategy] = useState("light");
  const [permanentHashtags, setPermanentHashtags] = useState("#yourbrand");
  const [hashtagBank, setHashtagBank] = useState("#viral\n#facebook\n#growth\n#motivation");
  const [hashtagsPerPost, setHashtagsPerPost] = useState<number>(4);
  const [engagementStyle, setEngagementStyle] = useState(
    "friendly, quick replies, asks follow-up questions",
  );
  const [storyEnabled, setStoryEnabled] = useState(false);
  const [storyShareAllPosts, setStoryShareAllPosts] = useState(false);
  const [storyDelaySeconds, setStoryDelaySeconds] = useState<number>(20);
  const [storyTemplate, setStoryTemplate] = useState<"twitter_dark" | "twitter_light" | "text_only">("twitter_dark");
  const [recentHeadlinesDays, setRecentHeadlinesDays] = useState<number>(10);

  const [scheduleType, setScheduleType] = useState<"frequency" | "custom">(
    "frequency",
  );
  const [timezone, setTimezone] = useState("America/New_York");
  const [customTimes, setCustomTimes] = useState("09:00,13:00,17:00");

  const [submitting, setSubmitting] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    let mounted = true;
    setLoadingPages(true);
    Promise.all([
      apiGetJson<PageConn[]>(`/pages?user_id=${userId}`),
      apiGetJson<AgentTemplate[]>(`/agents?user_id=${userId}`),
    ])
      .then(([pageData, agentData]) => {
        if (!mounted) return;
        setPages(pageData);
        setTemplates(agentData);
        if (!pageInternalId && pageData.length) setPageInternalId(String(pageData[0].id));
      })
      .catch(() => {
        if (!mounted) return;
        setPages([]);
        setTemplates([]);
      })
      .finally(() => {
        if (!mounted) return;
        setLoadingPages(false);
      });
    return () => {
      mounted = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  function applyTemplate(agent: AgentTemplate) {
    // Do not override: name, description, pageInternalId.
    setPersonality(String(agent.personality || ""));
    setTone(String(agent.tone || ""));
    setWritingStyle(String(agent.writing_style || ""));
    setInstructions(String(agent.instructions || ""));
    setPostingFrequency(Number(agent.posting_frequency ?? 3));

    setAutoReplyEnabled(Boolean(agent.auto_reply_enabled));
    setMaxRepliesPerHour(Number(agent.max_replies_per_hour ?? 15));
    setAutolikeEnabled(Boolean(agent.autolike_enabled));
    setLikeCommentsEnabled(Boolean(agent.like_comments_enabled));
    setMaxLikesPerHour(Number(agent.max_likes_per_hour ?? 60));
    setPinEnabled(Boolean(agent.pin_enabled));
    setPinMinLikeCount(Number(agent.pin_min_like_count ?? 3));
    setPinTopN(Number(agent.pin_top_n ?? 1));

    const g = (agent.guardrails || {}) as Record<string, unknown>;
    setPreviewMode(Boolean((g as { preview_mode?: unknown }).preview_mode ?? true));
    const forbidden = (g as { forbidden_words?: unknown }).forbidden_words;
    const allow = (g as { allow_domains?: unknown }).allow_domains;
    setForbiddenWords(Array.isArray(forbidden) ? forbidden.map((x) => String(x)).join(", ") : "");
    setAllowDomains(Array.isArray(allow) ? allow.map((x) => String(x)).join(", ") : "");

    const mix = (agent.content_mix || {}) as Record<string, unknown>;
    const asNum = (k: string, d: number) => Number(mix[k] ?? d);
    setMixMeme(asNum("meme", 40));
    setMixEducational(asNum("educational", 30));
    setMixNews(asNum("news", 20));
    setMixCommunity(asNum("community", 10));
    setMixStory(asNum("story", 0));

    const sched = (agent.posting_schedule || {}) as Record<string, unknown>;
    const typ = String(sched["type"] ?? "frequency");
    const tz = String(sched["timezone"] ?? "America/New_York");
    setTimezone(tz);
    if (typ === "custom") {
      setScheduleType("custom");
      const times = Array.isArray(sched["times"]) ? (sched["times"] as unknown[]).map((x) => String(x)) : [];
      setCustomTimes(times.join(","));
    } else {
      setScheduleType("frequency");
    }

    setHashtagsStrategy(String(agent.hashtags_strategy || "light"));
    setPermanentHashtags((agent.permanent_hashtags || []).join(" "));
    setHashtagBank((agent.hashtag_bank || []).join("\n"));
    setHashtagsPerPost(Number(agent.hashtags_per_post ?? 4));
    setEngagementStyle(String(agent.engagement_style || ""));

    const qm = (agent.quote_template_mix || {}) as Record<string, unknown>;
    setQuoteEnabled((prev) => {
      const out: Record<string, boolean> = { ...prev };
      for (const t of quoteTemplates) {
        const raw = qm[t.id];
        const w = typeof raw === "number" ? raw : Number(raw ?? NaN);
        out[t.id] = Number.isFinite(w) ? w > 0 : true;
      }
      return out;
    });

    setStoryEnabled(Boolean(agent.story_enabled ?? false));
    setStoryShareAllPosts(Boolean(agent.story_share_all_posts ?? false));
    setStoryDelaySeconds(Number(agent.story_delay_seconds ?? 20));
    const st = String(agent.story_template || "twitter_dark");
    setStoryTemplate(st === "text_only" ? "text_only" : st === "twitter_light" ? "twitter_light" : "twitter_dark");

    setRecentHeadlinesDays(Number(agent.recent_headlines_days ?? 10));
  }

  async function submit() {
    setErr(null);
    if (!name.trim()) {
      setErr("Agent Name is required.");
      return;
    }
    if (!pageInternalId) {
      setErr("Select a connected page first.");
      return;
    }

    const contentMix = {
      meme: mixMeme,
      educational: mixEducational,
      news: mixNews,
      community: mixCommunity,
      story: mixStory,
    };

    const postingSchedule =
      scheduleType === "custom"
        ? {
            type: "custom",
            timezone,
            times: customTimes
              .split(",")
              .map((s) => s.trim())
              .filter(Boolean),
          }
        : { type: "frequency", timezone, posts_per_day: postingFrequency };

    setSubmitting(true);
    try {
      const created = await apiPostJson<{ id: number }>("/agents", {
        user_id: userId,
        page_id: Number(pageInternalId),
        name,
        description,
        personality,
        tone,
        writing_style: writingStyle,
        instructions: instructions,
        posting_frequency: postingFrequency,
        content_mix: contentMix,
        posting_schedule: postingSchedule,
        hashtags_strategy: hashtagsStrategy,
        permanent_hashtags: permanentHashtags
          .split(/[\\s,]+/g)
          .map((s) => s.trim())
          .filter(Boolean),
        hashtag_bank: hashtagBank
          .split(/\\r?\\n/g)
          .map((s) => s.trim())
          .filter(Boolean),
        hashtags_per_post: Number(hashtagsPerPost),
        engagement_style: engagementStyle,
        auto_reply_enabled: autoReplyEnabled,
        max_replies_per_hour: maxRepliesPerHour,
        autolike_enabled: autolikeEnabled,
        like_comments_enabled: likeCommentsEnabled,
        max_likes_per_hour: maxLikesPerHour,
        pin_enabled: pinEnabled,
        pin_min_like_count: pinMinLikeCount,
        pin_top_n: pinTopN,
        guardrails: {
          preview_mode: previewMode,
          forbidden_words: forbiddenWords
            .split(",")
            .map((s) => s.trim())
            .filter(Boolean),
          allow_domains: allowDomains
            .split(",")
            .map((s) => s.trim())
            .filter(Boolean)
            .map((s) => s.toLowerCase()),
        },
        template_mix: {
          text_only: 100,
        },
        quote_template_mix: Object.fromEntries(
          quoteTemplates.map((t) => [t.id, quoteEnabled[t.id] ? 1 : 0]),
        ),
        story_enabled: storyEnabled,
        story_share_all_posts: storyShareAllPosts,
        story_delay_seconds: Number(storyDelaySeconds),
        story_template: storyTemplate,
        recent_headlines_days: Number(recentHeadlinesDays),
        status: "active",
      });

      const agentId = (created as { id?: number }).id;
      if (agentId) {
        const seedTopics = seedTopicsText
          .split("\n")
          .map((s) => s.trim())
          .filter(Boolean);
        if (seedTopics.length) {
          await apiPostJson("/topics/seed", { agent_id: agentId, topics: seedTopics }).catch(() => null);
        }
        if (rssUrl.trim()) {
          await apiPostJson("/topics/sources", {
            agent_id: agentId,
            kind: "rss",
            config: { url: rssUrl.trim() },
            enabled: true,
          }).catch(() => null);
        }
      }
      router.push("/agents");
      router.refresh();
    } catch (e: unknown) {
      const msg =
        e && typeof e === "object" && "message" in e
          ? String((e as { message: unknown }).message)
          : null;
      setErr(msg || "Failed to create agent");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="space-y-7">
      <TopBar
        title="Agent Builder"
        right={
          <Link
            href="/agents"
            className="inline-flex items-center justify-center rounded-xl border border-white/10 bg-white/5 px-4 py-2 text-sm font-medium transition hover:bg-white/10"
          >
            Back
          </Link>
        }
      />

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-[420px_1fr]">
        <div className="rounded-2xl border border-white/10 bg-white/5 p-5">
          <div className="text-sm text-white/65">Configuration</div>
          <div className="mt-4 space-y-3">
            <label className="block text-xs text-white/60">
              Copy settings from agent (optional)
              <select
                value={templateId}
                onChange={(e) => {
                  const next = e.target.value;
                  setTemplateId(next);
                  const picked = templates.find((a) => String(a.id) === String(next));
                  if (picked) applyTemplate(picked);
                }}
                className="mt-1 w-full rounded-xl border border-white/10 bg-black/20 px-3 py-2 text-sm text-white outline-none focus:border-white/20"
                disabled={templates.length === 0}
              >
                <option value="">None</option>
                {templates.map((a) => (
                  <option key={a.id} value={String(a.id)}>
                    {a.name} (#{a.id})
                  </option>
                ))}
              </select>
              <div className="mt-1 text-[11px] text-white/45">
                This pre-fills the configuration. You only need to set Name, Description, and Page for the new agent.
              </div>
            </label>

            <label className="block text-xs text-white/60">
              Agent Name
              <input
                value={name}
                onChange={(e) => setName(e.target.value)}
                className="mt-1 w-full rounded-xl border border-white/10 bg-black/20 px-3 py-2 text-sm text-white outline-none focus:border-white/20"
              />
            </label>
            <label className="block text-xs text-white/60">
              Description
              <textarea
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                rows={3}
                className="mt-1 w-full resize-none rounded-xl border border-white/10 bg-black/20 px-3 py-2 text-sm text-white outline-none focus:border-white/20"
              />
            </label>
            <label className="block text-xs text-white/60">
              Page Connected
              <select
                value={pageInternalId}
                onChange={(e) => setPageInternalId(e.target.value)}
                className="mt-1 w-full rounded-xl border border-white/10 bg-black/20 px-3 py-2 text-sm text-white outline-none focus:border-white/20"
              >
                {loadingPages ? <option>Loading pages...</option> : null}
                {!loadingPages && pages.length === 0 ? (
                  <option value="">No pages connected</option>
                ) : null}
                {pages.map((p) => (
                  <option key={p.id} value={String(p.id)}>
                    {p.page_name || "Unnamed"} (id {p.id})
                  </option>
                ))}
              </select>
            </label>

            <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
              <label className="block text-xs text-white/60">
                Personality
                <input
                  value={personality}
                  onChange={(e) => setPersonality(e.target.value)}
                  className="mt-1 w-full rounded-xl border border-white/10 bg-black/20 px-3 py-2 text-sm text-white outline-none focus:border-white/20"
                />
              </label>
              <label className="block text-xs text-white/60">
                Tone
                <input
                  value={tone}
                  onChange={(e) => setTone(e.target.value)}
                  className="mt-1 w-full rounded-xl border border-white/10 bg-black/20 px-3 py-2 text-sm text-white outline-none focus:border-white/20"
                />
              </label>
            </div>

            <label className="block text-xs text-white/60">
              Writing Style
              <input
                value={writingStyle}
                onChange={(e) => setWritingStyle(e.target.value)}
                className="mt-1 w-full rounded-xl border border-white/10 bg-black/20 px-3 py-2 text-sm text-white outline-none focus:border-white/20"
              />
            </label>

            <label className="block text-xs text-white/60">
              Agent Instructions (posts + captions + comments)
              <textarea
                value={instructions}
                onChange={(e) => setInstructions(e.target.value)}
                rows={6}
                className="mt-1 w-full resize-none rounded-xl border border-white/10 bg-black/20 px-3 py-2 text-sm text-white outline-none focus:border-white/20"
                placeholder="Write like a real social media manager... (rules, voice, do/don't)"
              />
            </label>

            <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
              <label className="block text-xs text-white/60">
                Posting Frequency (posts/day)
                <input
                  type="number"
                  min={1}
                  max={24}
                  value={postingFrequency}
                  onChange={(e) => setPostingFrequency(Number(e.target.value))}
                  className="mt-1 w-full rounded-xl border border-white/10 bg-black/20 px-3 py-2 text-sm text-white outline-none focus:border-white/20"
                />
              </label>
              <label className="flex items-center gap-3 rounded-xl border border-white/10 bg-black/20 px-3 py-3 text-sm text-white/75">
                <input
                  type="checkbox"
                  checked={autoReplyEnabled}
                  onChange={(e) => setAutoReplyEnabled(e.target.checked)}
                />
                Auto Reply Enabled
              </label>
            </div>

            <div className="rounded-xl border border-white/10 bg-black/20 p-3">
              <div className="text-xs text-white/60">Quote Image Templates</div>
              <div className="mt-1 text-[11px] text-white/55">Pick which quote templates this agent is allowed to use.</div>
              <div className="mt-2 flex flex-wrap gap-2">
                <button
                  type="button"
                  onClick={() => setQuoteEnabled(Object.fromEntries(quoteTemplates.map((t) => [t.id, true])))}
                  className="rounded-lg border border-white/10 bg-white/5 px-2 py-1 text-[11px] text-white/75 hover:bg-white/10"
                >
                  Select all
                </button>
                <button
                  type="button"
                  onClick={() => setQuoteEnabled(Object.fromEntries(quoteTemplates.map((t) => [t.id, false])))}
                  className="rounded-lg border border-white/10 bg-white/5 px-2 py-1 text-[11px] text-white/75 hover:bg-white/10"
                >
                  Clear
                </button>
              </div>
              <div className="mt-2 grid grid-cols-1 gap-2 md:grid-cols-2">
                {quoteTemplates.map((t) => (
                  <label key={t.id} className="flex items-center gap-2 text-xs text-white/70">
                    <input
                      type="checkbox"
                      checked={Boolean(quoteEnabled[t.id])}
                      onChange={(e) =>
                        setQuoteEnabled((s) => ({
                          ...s,
                          [t.id]: e.target.checked,
                        }))
                      }
                    />
                    {t.label}
                  </label>
                ))}
              </div>
            </div>

            <div className="rounded-xl border border-white/10 bg-black/20 p-3">
              <div className="text-xs text-white/60">Content Types (Mix)</div>
              <div className="mt-3 grid grid-cols-2 gap-3 text-xs text-white/65">
                <label>
                  Memes (%)
                  <input
                    type="number"
                    value={mixMeme}
                    onChange={(e) => setMixMeme(Number(e.target.value))}
                    className="mt-1 w-full rounded-lg border border-white/10 bg-black/30 px-2 py-1.5 text-sm text-white outline-none"
                  />
                </label>
                <label>
                  Educational (%)
                  <input
                    type="number"
                    value={mixEducational}
                    onChange={(e) => setMixEducational(Number(e.target.value))}
                    className="mt-1 w-full rounded-lg border border-white/10 bg-black/30 px-2 py-1.5 text-sm text-white outline-none"
                  />
                </label>
                <label>
                  News (%)
                  <input
                    type="number"
                    value={mixNews}
                    onChange={(e) => setMixNews(Number(e.target.value))}
                    className="mt-1 w-full rounded-lg border border-white/10 bg-black/30 px-2 py-1.5 text-sm text-white outline-none"
                  />
                </label>
                <label>
                  Community (%)
                  <input
                    type="number"
                    value={mixCommunity}
                    onChange={(e) => setMixCommunity(Number(e.target.value))}
                    className="mt-1 w-full rounded-lg border border-white/10 bg-black/30 px-2 py-1.5 text-sm text-white outline-none"
                  />
                </label>
                <label>
                  Story (%)
                  <input
                    type="number"
                    value={mixStory}
                    onChange={(e) => setMixStory(Number(e.target.value))}
                    className="mt-1 w-full rounded-lg border border-white/10 bg-black/30 px-2 py-1.5 text-sm text-white outline-none"
                  />
                </label>
              </div>
            </div>

            <div className="rounded-xl border border-white/10 bg-black/20 p-3">
              <div className="text-xs text-white/60">Stories</div>
              <div className="mt-3 grid grid-cols-1 gap-3 text-xs text-white/70 md:grid-cols-2">
                <label className="flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={storyEnabled}
                    onChange={(e) => setStoryEnabled(e.target.checked)}
                  />
                  Enable Page Stories
                </label>
                <label className="flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={storyShareAllPosts}
                    onChange={(e) => setStoryShareAllPosts(e.target.checked)}
                    disabled={!storyEnabled}
                  />
                  Share every feed post to Stories
                </label>
                <label>
                  Story delay (seconds)
                  <input
                    type="number"
                    min={0}
                    value={storyDelaySeconds}
                    onChange={(e) => setStoryDelaySeconds(Number(e.target.value))}
                    className="mt-1 w-full rounded-lg border border-white/10 bg-black/30 px-2 py-1.5 text-sm text-white outline-none"
                    disabled={!storyEnabled}
                  />
                </label>
                <label>
                  Story template
                  <select
                    value={storyTemplate}
                    onChange={(e) => setStoryTemplate(e.target.value as "twitter_dark" | "twitter_light" | "text_only")}
                    className="mt-1 w-full rounded-lg border border-white/10 bg-black/30 px-2 py-1.5 text-sm text-white outline-none"
                    disabled={!storyEnabled}
                  >
                    <option value="twitter_dark">Twitter Dark</option>
                    <option value="twitter_light">Twitter Light</option>
                    <option value="text_only">Text only</option>
                  </select>
                </label>
                <label>
                  Recent headlines cache (days)
                  <input
                    type="number"
                    min={1}
                    max={30}
                    value={recentHeadlinesDays}
                    onChange={(e) => setRecentHeadlinesDays(Number(e.target.value))}
                    className="mt-1 w-full rounded-lg border border-white/10 bg-black/30 px-2 py-1.5 text-sm text-white outline-none"
                  />
                </label>
              </div>
              <div className="mt-2 text-[11px] text-white/55">
                Group posting/sharing requires additional permissions/app review. Use the Groups probe endpoint to see the exact Graph error.
              </div>
            </div>

            <div className="rounded-xl border border-white/10 bg-black/20 p-3">
              <div className="text-xs text-white/60">Hashtags</div>
              <label className="mt-3 block text-xs text-white/60">
                Strategy
                <select
                  value={hashtagsStrategy}
                  onChange={(e) => setHashtagsStrategy(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-white/10 bg-black/30 px-2 py-2 text-sm text-white outline-none"
                >
                  <option value="light">Light</option>
                  <option value="medium">Medium</option>
                  <option value="heavy">Heavy</option>
                </select>
              </label>
              <label className="mt-3 block text-xs text-white/60">
                Permanent hashtags (always included)
                <input
                  value={permanentHashtags}
                  onChange={(e) => setPermanentHashtags(e.target.value)}
                  placeholder="#yourbrand #yourtag"
                  className="mt-1 w-full rounded-lg border border-white/10 bg-black/30 px-2 py-2 text-sm text-white outline-none"
                />
              </label>
              <label className="mt-3 block text-xs text-white/60">
                Hashtag bank/group (one per line)
                <textarea
                  value={hashtagBank}
                  onChange={(e) => setHashtagBank(e.target.value)}
                  rows={4}
                  placeholder={"#viral\n#facebook\n#growth"}
                  className="mt-1 w-full resize-none rounded-lg border border-white/10 bg-black/30 px-2 py-2 text-sm text-white outline-none"
                />
              </label>
              <label className="mt-3 block text-xs text-white/60">
                Hashtags per post (non-permanent)
                <input
                  type="number"
                  min={0}
                  max={20}
                  value={hashtagsPerPost}
                  onChange={(e) => setHashtagsPerPost(Number(e.target.value))}
                  className="mt-1 w-full rounded-lg border border-white/10 bg-black/30 px-2 py-2 text-sm text-white outline-none"
                />
              </label>
            </div>

            <div className="rounded-xl border border-white/10 bg-black/20 p-3">
              <div className="text-xs text-white/60">Text Posts</div>
              <div className="mt-2 text-[11px] text-white/55">
                Feed text posts are always text-only. Twitter Light/Dark are image templates and can be used for Quote/Image posts
                (and as the Story snapshot style).
              </div>
            </div>

            <div className="rounded-xl border border-white/10 bg-black/20 p-3">
              <div className="text-xs text-white/60">Posting Schedule</div>
              <div className="mt-3 grid grid-cols-1 gap-3 md:grid-cols-2">
                <label className="block text-xs text-white/60">
                  Type
                  <select
                    value={scheduleType}
                    onChange={(e) =>
                      setScheduleType(e.target.value as "frequency" | "custom")
                    }
                    className="mt-1 w-full rounded-lg border border-white/10 bg-black/30 px-2 py-2 text-sm text-white outline-none"
                  >
                    <option value="frequency">Frequency</option>
                    <option value="custom">Custom</option>
                  </select>
                </label>
                <label className="block text-xs text-white/60">
                  Timezone
                  <input
                    value={timezone}
                    onChange={(e) => setTimezone(e.target.value)}
                    className="mt-1 w-full rounded-lg border border-white/10 bg-black/30 px-2 py-2 text-sm text-white outline-none"
                  />
                </label>
              </div>
              {scheduleType === "custom" ? (
                <label className="mt-3 block text-xs text-white/60">
                  Times (comma-separated HH:MM)
                  <input
                    value={customTimes}
                    onChange={(e) => setCustomTimes(e.target.value)}
                    className="mt-1 w-full rounded-lg border border-white/10 bg-black/30 px-2 py-2 text-sm text-white outline-none"
                  />
                </label>
              ) : null}
            </div>

            <label className="block text-xs text-white/60">
              Hashtags Strategy
              <input
                value={hashtagsStrategy}
                onChange={(e) => setHashtagsStrategy(e.target.value)}
                className="mt-1 w-full rounded-xl border border-white/10 bg-black/20 px-3 py-2 text-sm text-white outline-none focus:border-white/20"
              />
            </label>
            <label className="block text-xs text-white/60">
              Engagement Style
              <input
                value={engagementStyle}
                onChange={(e) => setEngagementStyle(e.target.value)}
                className="mt-1 w-full rounded-xl border border-white/10 bg-black/20 px-3 py-2 text-sm text-white outline-none focus:border-white/20"
              />
            </label>

            <div className="rounded-xl border border-white/10 bg-black/20 p-3">
              <div className="text-xs text-white/60">Safety + Approval</div>
              <label className="mt-3 flex items-center gap-2 text-xs text-white/65">
                <input
                  type="checkbox"
                  checked={previewMode}
                  onChange={(e) => setPreviewMode(e.target.checked)}
                />
                Preview mode (requires approval before posting)
              </label>
              <label className="mt-3 block text-xs text-white/60">
                Max replies per hour
                <input
                  type="number"
                  value={maxRepliesPerHour}
                  onChange={(e) => setMaxRepliesPerHour(Number(e.target.value))}
                  className="mt-1 w-full rounded-lg border border-white/10 bg-black/30 px-2 py-2 text-sm text-white outline-none"
                />
              </label>
              <label className="mt-3 block text-xs text-white/60">
                Forbidden words (comma-separated)
                <input
                  value={forbiddenWords}
                  onChange={(e) => setForbiddenWords(e.target.value)}
                  placeholder="e.g. guaranteed, get-rich-quick"
                  className="mt-1 w-full rounded-lg border border-white/10 bg-black/30 px-2 py-2 text-sm text-white outline-none"
                />
              </label>
              <label className="mt-3 block text-xs text-white/60">
                Allowed link domains (comma-separated, optional)
                <input
                  value={allowDomains}
                  onChange={(e) => setAllowDomains(e.target.value)}
                  placeholder="example.com, mysite.com"
                  className="mt-1 w-full rounded-lg border border-white/10 bg-black/30 px-2 py-2 text-sm text-white outline-none"
                />
              </label>
            </div>

            <div className="rounded-xl border border-white/10 bg-black/20 p-3">
              <div className="text-xs text-white/60">Engagement Settings</div>
              <label className="mt-3 flex items-center gap-2 text-xs text-white/65">
                <input
                  type="checkbox"
                  checked={autolikeEnabled}
                  onChange={(e) => setAutolikeEnabled(e.target.checked)}
                />
                Autolike posts
              </label>
              <label className="mt-2 flex items-center gap-2 text-xs text-white/65">
                <input
                  type="checkbox"
                  checked={likeCommentsEnabled}
                  onChange={(e) => setLikeCommentsEnabled(e.target.checked)}
                />
                Like comments
              </label>
              <label className="mt-3 block text-xs text-white/60">
                Max likes per hour
                <input
                  type="number"
                  value={maxLikesPerHour}
                  onChange={(e) => setMaxLikesPerHour(Number(e.target.value))}
                  className="mt-1 w-full rounded-lg border border-white/10 bg-black/30 px-2 py-2 text-sm text-white outline-none"
                />
              </label>
              <label className="mt-3 flex items-center gap-2 text-xs text-white/65">
                <input
                  type="checkbox"
                  checked={pinEnabled}
                  onChange={(e) => setPinEnabled(e.target.checked)}
                />
                Auto-pin top comment (internal)
              </label>
              <div className="mt-3 grid grid-cols-2 gap-3">
                <label className="text-xs text-white/60">
                  Pin min likes
                  <input
                    type="number"
                    value={pinMinLikeCount}
                    onChange={(e) => setPinMinLikeCount(Number(e.target.value))}
                    className="mt-1 w-full rounded-lg border border-white/10 bg-black/30 px-2 py-1.5 text-sm text-white outline-none"
                  />
                </label>
                <label className="text-xs text-white/60">
                  Pin top N
                  <input
                    type="number"
                    value={pinTopN}
                    onChange={(e) => setPinTopN(Number(e.target.value))}
                    className="mt-1 w-full rounded-lg border border-white/10 bg-black/30 px-2 py-1.5 text-sm text-white outline-none"
                  />
                </label>
              </div>
            </div>

            <div className="rounded-xl border border-white/10 bg-black/20 p-3">
              <div className="text-xs text-white/60">Topic Sources</div>
              <label className="mt-3 block text-xs text-white/60">
                Seed topics (one per line)
                <textarea
                  value={seedTopicsText}
                  onChange={(e) => setSeedTopicsText(e.target.value)}
                  rows={4}
                  placeholder="Write 5-20 topics your audience cares about..."
                  className="mt-1 w-full resize-none rounded-lg border border-white/10 bg-black/30 px-2 py-2 text-sm text-white outline-none"
                />
              </label>
              <label className="mt-3 block text-xs text-white/60">
                RSS feed URL (optional)
                <input
                  value={rssUrl}
                  onChange={(e) => setRssUrl(e.target.value)}
                  placeholder="https://example.com/rss"
                  className="mt-1 w-full rounded-lg border border-white/10 bg-black/30 px-2 py-2 text-sm text-white outline-none"
                />
              </label>
              <div className="mt-2 text-[11px] text-white/50">
                You can add/edit sources later in the Topics page.
              </div>
            </div>

            {err ? <div className="text-xs text-rose-200">{err}</div> : null}

            <button
              type="button"
              onClick={submit}
              disabled={submitting}
              className={[
                "w-full rounded-xl px-4 py-2 text-sm font-medium transition",
                "border border-white/10 bg-white/5 hover:bg-white/10",
                submitting ? "opacity-70" : "",
              ].join(" ")}
            >
              {submitting ? "Creating..." : "Create Agent"}
            </button>
          </div>
        </div>

        <div className="rounded-2xl border border-white/10 bg-white/5 p-5">
          <div className="text-sm text-white/65">Notes</div>
          <div className="mt-4 space-y-3 text-sm text-white/70">
            <div className="rounded-xl border border-white/10 bg-black/20 p-3">
              Agents run concurrently via the orchestrator when enabled. Each
              agent manages its own content generation, posting, comment
              pipeline, and analytics review.
            </div>
            <div className="rounded-xl border border-white/10 bg-black/20 p-3">
              Auto Reply toggle controls whether the comment pipeline publishes
              replies. Comments are still fetched and classified for visibility.
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
