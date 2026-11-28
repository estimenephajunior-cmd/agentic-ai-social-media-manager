"use client";

import { useEffect, useMemo, useRef, useState } from "react";

import {runJob, type Job} from "@/lib/jobs";
import {JobNotice} from "@/components/JobNotice";
import {MediaPreview} from "@/components/MediaPreview";
import {localInputToUtc} from "@/lib/display-time";
import Link from "next/link";

import { apiBaseUrl, apiGetJson, apiPostJson } from "@/lib/api";

type ContentType =
  | "text_post"
  | "story_image"
  | "hashtags"
  | "caption"
  | "meme_post"
  | "quote_image"
  | "carousel_post"
  | "reel_script";

type AgentRow = { id: number; name: string; page_id: number; tone?: string | null; writing_style?: string | null; story_enabled?: boolean; story_share_all_posts?: boolean };
type PageRow = { id: number; page_id: string; platform: string; page_name?: string | null };

type ContentGenerateResponse = {
  agent_id: number;
  platform: "facebook";
  content_type: ContentType;
  topic: string;
  provider: string;
  output: Record<string, unknown>;
};

type MediaAssetResponse = {
  asset_id: number;
  agent_id: number;
  kind: "quote_image" | "meme" | "infographic" | "carousel_slide" | "twitter_style";
  provider: string;
  prompt: string;
  url?: string | null;
};

type PostResponse = {
  id: number;
  agent_id: number;
  page_id: number;
  content: string;
  media_url?: string | null;
  content_type: string;
  post_status: string;
  scheduled_time?: string | null;
  published_time?: string | null;
};

function toAbsoluteUrl(maybeUrl: string | null | undefined) {
  if (!maybeUrl) return null;
  if (maybeUrl.startsWith("http://") || maybeUrl.startsWith("https://")) return maybeUrl;
  if (maybeUrl.startsWith("/")) return `${apiBaseUrl()}${maybeUrl}`;
  return maybeUrl;
}

function joinHashtags(raw: unknown) {
  const tags = Array.isArray(raw) ? raw : [];
  const cleaned = tags
    .map((t) => String(t || "").trim())
    .filter(Boolean)
    .map((t) => (t.startsWith("#") ? t : `#${t.replace(/\s+/g, "")}`));
  return cleaned.length ? `\n\n${cleaned.join(" ")}` : "";
}

function composeDraft(res: ContentGenerateResponse) {
  const out = res.output || {};
  const get = (k: string) => out[k];

  if (res.content_type === "text_post") {
    const body = [...new Set(["hook", "insight", "body", "call_to_action"].map((k) => String(get(k) || "").trim()).filter(Boolean))].join("\n\n");
    return `${body}${joinHashtags(get("hashtags"))}`.trim();
  }
  if (res.content_type === "story_image") return String(get("story_text") || "").trim();
  if (res.content_type === "caption") {
    const caption = String(get("caption") || "").trim();
    return `${caption}${joinHashtags(get("hashtags"))}`.trim();
  }
  if (res.content_type === "hashtags") {
    return joinHashtags(get("hashtags")).trim();
  }
  if (res.content_type === "meme_post") {
    const caption = String(get("caption") || "").trim();
    return `${caption}${joinHashtags(get("hashtags"))}`.trim();
  }
  if (res.content_type === "quote_image") {
    const caption = String(get("caption") || "").trim();
    return `${caption}${joinHashtags(get("hashtags"))}`.trim();
  }
  if (res.content_type === "carousel_post") {
    const caption = String(get("caption") || "").trim();
    return `${caption}${joinHashtags(get("hashtags"))}`.trim();
  }
  if (res.content_type === "reel_script") {
    const caption = String(get("caption") || "").trim();
    const hook = String(get("hook") || "").trim();
    const beats = Array.isArray(get("beats")) ? (get("beats") as unknown[]).map((x) => `- ${String(x)}`) : [];
    const cta = String(get("call_to_action") || "").trim();
    const body = [hook, beats.join("\n"), cta].filter(Boolean).join("\n\n");
    return `${caption ? `${caption}\n\n` : ""}${body}${joinHashtags(get("hashtags"))}`.trim();
  }
  return JSON.stringify(out, null, 2);
}

export function StudioClient() {
  const userId = Number(process.env.NEXT_PUBLIC_DEMO_USER_ID || 1);
  const [job,setJob]=useState<Job|null>(null);
  const [timezone,setTimezone]=useState("America/New_York");
  const createKey=useRef<string|null>(null);
  const storyKey=useRef<string|null>(null);
  const [agents, setAgents] = useState<AgentRow[]>([]);
  const [pages, setPages] = useState<PageRow[]>([]);

  const [agentId, setAgentId] = useState<string>("");
  const [pageId, setPageId] = useState<string>("");

  const [topic, setTopic] = useState("Create a viral Facebook post about crypto risk management");
  const [contentType, setContentType] = useState<ContentType>("text_post");
  const [loading, setLoading] = useState(false);
  const [out, setOut] = useState<ContentGenerateResponse | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const [draft, setDraft] = useState<string>("");
  const [scheduledLocal, setScheduledLocal] = useState<string>("");
  const [media, setMedia] = useState<MediaAssetResponse | null>(null);
  const [carouselMedia, setCarouselMedia] = useState<MediaAssetResponse[]>([]);
  const [quoteTemplate, setQuoteTemplate] = useState<string>("auto");
  const [quoteText, setQuoteText] = useState<string>("");
  const [quoteAttribution, setQuoteAttribution] = useState<string>("");
  const [quoteBackgroundPrompt, setQuoteBackgroundPrompt] = useState<string>("");
  const [alsoShareToStory, setAlsoShareToStory] = useState(false);
  const [creating, setCreating] = useState(false);
  const [created, setCreated] = useState<PostResponse | null>(null);

  const selectedAgent = useMemo(() => {
    const id = Number(agentId);
    return agents.find((a) => a.id === id) || null;
  }, [agents, agentId]);

  const selectedPage = useMemo(() => {
    const id = Number(pageId);
    return pages.find((p) => p.id === id) || null;
  }, [pages, pageId]);

  useEffect(() => {
    let cancelled = false;
    apiGetJson<{timezone?:string}>("/auth/me").then(u=>{if(!cancelled)setTimezone(u.timezone||"America/New_York")}).catch(()=>{});
    async function load() {
      try {
        const [a, p] = await Promise.all([
          apiGetJson<AgentRow[]>(`/agents?user_id=${userId}`),
          apiGetJson<PageRow[]>(`/pages?user_id=${userId}`),
        ]);
        if (cancelled) return;
        setAgents(a);
        setPages(p);
        const firstAgent = a[0];
        if (firstAgent) {
          setAgentId(String(firstAgent.id));
          setPageId(String(firstAgent.page_id));
        } else if (p[0]) {
          setPageId(String(p[0].id));
        }
      } catch {
        if (cancelled) return;
        setAgents([]);
        setPages([]);
      }
    }
    void load();
    return () => {
      cancelled = true;
    };
  }, [userId]);

  // Keep the image text seeded from the generated quote/draft, but don't overwrite user edits.
  useEffect(() => {
    if (!quoteText.trim() && draft.trim()) {
      setQuoteText(draft.trim());
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [draft]);

  async function generate() {
    setLoading(true);
    setErr(null);
    setCreated(null);
    createKey.current=null;
    storyKey.current=null;
    try {
      const res = await runJob<ContentGenerateResponse>("content", {
        agent_id: Number(agentId || 0),
        platform: "facebook",
        content_type: contentType,
        spec: {
          topic,
          tone: ["funny", "engaging", "short"],
          include_hook: true,
          include_insight: true,
          include_call_to_action: true,
          include_question: true,
        },
        max_chars: 600,
      }, setJob);
      setOut(res);
      setDraft(composeDraft(res));
      setMedia(null);
      setCarouselMedia([]);

      if (res.content_type === "quote_image") {
        const o = res.output || {};
        setQuoteText(String(o["quote"] || "").trim());
        setQuoteAttribution(String(o["attribution"] || "").trim());
        setQuoteBackgroundPrompt(String(o["image_prompt"] || "").trim());
      }
    } catch (e: unknown) {
      const msg =
        e && typeof e === "object" && "message" in e
          ? String((e as { message: unknown }).message)
          : null;
      setErr(msg || "Failed to generate");
    } finally {
      setLoading(false);
    }
  }

  const suggestedMediaReq = useMemo(() => {
    if (!out) return null;
    const o = out.output || {};
    const get = (k: string) => o[k];
    if (out.content_type === "meme_post") {
      return {
        kind: "meme" as const,
        top_text: String(get("top_text") || "").trim(),
        bottom_text: String(get("bottom_text") || "").trim(),
        image_prompt: String(get("image_prompt") || "").trim() || undefined,
      };
    }
    if (out.content_type === "quote_image") {
      return {
        kind: "quote_image" as const,
        text: String(get("quote") || "").trim(),
        attribution: String(get("attribution") || "").trim() || undefined,
        image_prompt: String(get("image_prompt") || "").trim() || undefined,
      };
    }
    if (out.content_type === "carousel_post") {
      const slides = Array.isArray(get("slides")) ? (get("slides") as unknown[]) : [];
      return {
        kind: "carousel_slide" as const,
        title: String(get("title") || "").trim() || "Carousel",
        text: String(slides[0] || "").trim(),
        image_prompt: String(get("cover_image_prompt") || "").trim() || undefined,
      };
    }
    return null;
  }, [out]);

  const quoteTemplates = useMemo(
    () => [
      { id: "auto", label: "Auto (Agent selection)" },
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
    ],
    [],
  );

  const mediaJob=(payload:unknown)=>runJob<MediaAssetResponse>("media",payload,setJob);

  async function generateMedia() {
    if (!suggestedMediaReq) return;
    setErr(null);
    setLoading(true);
    try {
      if (out?.content_type === "carousel_post") {
        const slides = Array.isArray(out.output.slides) ? out.output.slides.slice(0, 10) : [];
        if (slides.length < 2) throw new Error("A carousel needs at least two slides.");
        const assets: MediaAssetResponse[] = [];
        for (const text of slides) {
          assets.push(await mediaJob( {
            agent_id: Number(agentId), provider: "render", kind: "carousel_slide",
            size: "1024x1024", title: String(out.output.title || "Carousel"), text: String(text),
          }));
        }
        setCarouselMedia(assets);
        setMedia(assets[0]);
        return;
      }
      const res = await mediaJob( {
        agent_id: Number(agentId || 0),
        provider: "render",
        size: "1024x1024",
        ...suggestedMediaReq,
        ...(suggestedMediaReq.kind === "quote_image" && quoteTemplate !== "auto"
          ? { template: quoteTemplate }
          : {}),
      });
      setMedia(res);
      setCarouselMedia([]);
    } catch (e: unknown) {
      const msg =
        e && typeof e === "object" && "message" in e
          ? String((e as { message: unknown }).message)
          : null;
      setErr(msg || "Failed to generate media");
    } finally {
      setLoading(false);
    }
  }

  async function renderQuoteCard() {
    // Backward-compatible handler name; now renders ANY template (quote templates + twitter templates).
    setErr(null);
    setLoading(true);
    setCarouselMedia([]);
    try {
      const a = selectedAgent;
      const text = quoteText.trim() || draft.trim() || " ";

      // Twitter templates are rendered via the twitter_style renderer.
      if (quoteTemplate === "twitter_light" || quoteTemplate === "twitter_dark") {
        const res = await mediaJob( {
          agent_id: Number(agentId || 0),
          kind: "twitter_style",
          provider: "render",
          size: "1200x675",
          template: quoteTemplate,
          display_name: a?.name || "Agent",
          handle: a?.name ? `@${a.name.toLowerCase().replace(/[^a-z0-9_]+/g, "").slice(0, 15)}` : "@agent",
          verified: true,
          text: text,
        });
        setMedia(res);
        return;
      }

      // All other templates use quote_image.
      const res = await mediaJob( {
        agent_id: Number(agentId || 0),
        kind: "quote_image",
        provider: "render",
        size: "1024x1024",
        text: text,
        attribution: quoteAttribution.trim() || undefined,
        image_prompt: quoteBackgroundPrompt.trim() || undefined,
        ...(quoteTemplate !== "auto" ? { template: quoteTemplate } : {}),
      });
      setMedia(res);
    } catch (e: unknown) {
      const msg =
        e && typeof e === "object" && "message" in e
          ? String((e as { message: unknown }).message)
          : null;
      setErr(msg || "Failed to render template");
    } finally {
      setLoading(false);
    }
  }

  async function createPost(mode: "draft" | "schedule" | "publish") {
    setCreating(true);
    setErr(null);
    try {
      const scheduled_time = scheduledLocal ? localInputToUtc(scheduledLocal,timezone) : null;
      if (mode === "schedule" && (!scheduled_time || new Date(scheduled_time).getTime() <= Date.now())) {
        throw new Error("Choose a future date and time before scheduling.");
      }
      if (out && (out.agent_id !== Number(agentId) || out.content_type !== contentType)) {
        throw new Error("Generate content for the selected agent and content type first.");
      }
      if (contentType === "carousel_post" && carouselMedia.length < 2) {
        throw new Error("Generate the carousel images before creating the post.");
      }
      const isStoryOnly = contentType === "story_image";

      // Stories require an image. If none exists, generate a vertical snapshot from the current draft text.
      let storyMediaUrl = media?.url || null;
      if (isStoryOnly && !storyMediaUrl) {
        const a = selectedAgent;
        const storyAsset = await mediaJob( {
          agent_id: Number(agentId || 0),
          kind: "twitter_style",
          provider: "render",
          size: "1080x1920",
          template: "twitter_dark",
          display_name: a?.name || "Agent",
          handle: a?.name ? `@${a.name.toLowerCase().replace(/[^a-z0-9_]+/g, "").slice(0, 15)}` : "@agent",
          verified: true,
          text: draft.trim() || " ",
        });
        setMedia(storyAsset);
        storyMediaUrl = storyAsset.url || null;
      }

      createKey.current ||= crypto.randomUUID();
      const res = await apiPostJson<PostResponse>("/posts", {
        idempotency_key:createKey.current,
        agent_id: Number(agentId || 0),
        page_id: Number(pageId || 0),
        content: draft.trim(),
        media_url: isStoryOnly ? storyMediaUrl : media?.url || null,
        media_urls: contentType === "carousel_post" ? carouselMedia.map((asset) => asset.url).filter(Boolean) : [],
        content_type: isStoryOnly ? "story_image" : contentType === "carousel_post" ? "carousel_post" : (media?.url ? "image_post" : "text_post"),
        scheduled_time: mode === "schedule" ? scheduled_time : null,
        publish_now: mode === "publish",
        approved: mode !== "draft",
      });
      setCreated(res);

      // Manual studio workflow: also create a Story post record next to the feed post.
      if (!isStoryOnly && alsoShareToStory && !(selectedAgent?.story_enabled && selectedAgent.story_share_all_posts)) {
        let storyUrl = media?.url || null;
        if (!storyUrl) {
          const a = selectedAgent;
          const storyAsset = await mediaJob( {
            agent_id: Number(agentId || 0),
            kind: "twitter_style",
            provider: "render",
            size: "1080x1920",
            template: "twitter_dark",
            display_name: a?.name || "Agent",
            handle: a?.name ? `@${a.name.toLowerCase().replace(/[^a-z0-9_]+/g, "").slice(0, 15)}` : "@agent",
            verified: true,
            text: draft.trim() || " ",
          });
          storyUrl = storyAsset.url || null;
        }

        if (storyUrl) {
          await apiPostJson<PostResponse>("/posts", {
            idempotency_key:storyKey.current ||= crypto.randomUUID(),
            agent_id: Number(agentId || 0),
            page_id: Number(pageId || 0),
            content: draft.trim(),
            media_url: storyUrl,
            content_type: "story_image",
            scheduled_time: mode === "schedule" ? scheduled_time : null,
            publish_now: mode === "publish",
            approved: mode !== "draft",
          });
        }
      }
    } catch (e: unknown) {
      const msg =
        e && typeof e === "object" && "message" in e
          ? String((e as { message: unknown }).message)
          : null;
      setErr(msg || "Failed to create post");
    } finally {
      setCreating(false);
    }
  }

  return (
    <div className="grid min-w-0 grid-cols-1 gap-4 xl:grid-cols-[320px_minmax(0,1fr)]">
      <div className="min-w-0 rounded-2xl border border-white/10 bg-white/5 p-5">
        <div className="text-sm text-white/65">Generate Draft</div>
        <div className="mt-3"><JobNotice job={job}/></div>
        <div className="mt-4 space-y-3">
          <label className="block text-xs text-white/60">
            Agent
            <select
              value={agentId}
              onChange={(e) => {
                const next = e.target.value;
                setAgentId(next);
                const a = agents.find((x) => x.id === Number(next));
                if (a) setPageId(String(a.page_id));
              }}
              className="mt-1 w-full rounded-xl border border-white/10 bg-black/20 px-3 py-2 text-sm text-white outline-none focus:border-white/20"
            >
              {agents.map((a) => (
                <option key={a.id} value={String(a.id)}>
                  {a.name} (#{a.id})
                </option>
              ))}
              {agents.length === 0 ? <option value="">No agents yet</option> : null}
            </select>
          </label>

          <label className="block text-xs text-white/60">
            Page
            <select
              value={pageId}
              disabled={Boolean(selectedAgent)}
              onChange={(e) => setPageId(e.target.value)}
              className="mt-1 w-full rounded-xl border border-white/10 bg-black/20 px-3 py-2 text-sm text-white outline-none focus:border-white/20"
            >
              {pages.map((p) => (
                <option key={p.id} value={String(p.id)}>
                  {(p.page_name || p.page_id) + ` (${p.platform})`}
                </option>
              ))}
              {pages.length === 0 ? <option value="">No pages connected</option> : null}
            </select>
          </label>

          <label className="block text-xs text-white/60">
            Content Type
            <select
              value={contentType}
              onChange={(e) => setContentType(e.target.value as ContentType)}
              className="mt-1 w-full rounded-xl border border-white/10 bg-black/20 px-3 py-2 text-sm text-white outline-none focus:border-white/20"
            >
              <option value="text_post">Text Post</option>
              <option value="story_image">Story (Image)</option>
              <option value="hashtags">Hashtags Only</option>
              <option value="caption">Caption</option>
              <option value="meme_post">Meme Post</option>
              <option value="quote_image">Quote Image</option>
              <option value="carousel_post">Carousel</option>
              <option value="reel_script">Reel Script</option>
            </select>
          </label>
          <label className="block text-xs text-white/60">
            Topic / Prompt
            <textarea
              value={topic}
              onChange={(e) => setTopic(e.target.value)}
              rows={5}
              className="mt-1 w-full resize-none rounded-xl border border-white/10 bg-black/20 px-3 py-2 text-sm text-white outline-none focus:border-white/20"
            />
          </label>

          <button
            type="button"
            onClick={generate}
            disabled={loading || !agentId}
            className={[
              "w-full rounded-xl px-4 py-2 text-sm font-medium transition",
              "border border-white/10 bg-white/5 hover:bg-white/10",
              loading ? "opacity-70" : "",
            ].join(" ")}
          >
            {loading ? "Generating..." : "Generate"}
          </button>

          {suggestedMediaReq ? (
            <button
              type="button"
              onClick={generateMedia}
              disabled={loading || !agentId}
              className={[
                "w-full rounded-xl px-4 py-2 text-sm font-medium transition",
                "border border-white/10 bg-black/20 hover:bg-black/30",
                loading ? "opacity-70" : "",
              ].join(" ")}
            >
              {media?.url ? "Regenerate Image" : "Generate Image"}
            </button>
          ) : null}

          {err ? <div className="text-xs text-rose-200">{err}</div> : null}
          {!agentId ? (
            <div className="text-xs text-white/55">
              Create an agent first (Agents page), then come back to generate drafts.
            </div>
          ) : null}
        </div>
      </div>

      <div className="min-w-0 rounded-2xl border border-white/10 bg-white/5 p-5">
        <div className="flex items-center justify-between gap-4">
          <div className="text-sm text-white/65">Preview</div>
          {created ? (
            <div className="text-xs text-white/55">
              Created post #{created.id} ({created.post_status}). <Link href="#saved" className="underline">Open saved content above</Link>. Generate new content to create another post.
            </div>
          ) : null}
        </div>

        <div className="mt-4 grid grid-cols-1 gap-4 lg:grid-cols-[1fr_320px]">
          <div className="rounded-xl border border-white/10 bg-black/20 p-4">
            <div className="text-xs text-white/55">Post text (editable)</div>
            <textarea
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              rows={10}
              className="mt-2 w-full resize-none rounded-xl border border-white/10 bg-black/30 px-3 py-2 text-sm text-white outline-none focus:border-white/20"
              placeholder="Generate a draft to start editing..."
            />

            <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2">
              <label className="flex items-center gap-2 rounded-xl border border-white/10 bg-black/30 px-3 py-2 text-xs text-white/70">
                <input
                  type="checkbox"
                  checked={alsoShareToStory}
                  onChange={(e) => setAlsoShareToStory(e.target.checked)}
                  disabled={contentType === "story_image"}
                />
                Also share this post to Stories
              </label>
              <label className="block text-xs text-white/60">
                Schedule time (optional)
                <input
                  type="datetime-local"
                  value={scheduledLocal}
                  onChange={(e) => setScheduledLocal(e.target.value)}
                  className="mt-1 w-full rounded-xl border border-white/10 bg-black/30 px-3 py-2 text-sm text-white outline-none focus:border-white/20"
                />
              </label>
              <div className="flex items-end gap-2">
                <button
                  type="button"
                  onClick={() => createPost("draft")}
                  disabled={creating || Boolean(created) || !draft.trim() || !agentId || !pageId}
                  className={[
                    "flex-1 rounded-xl px-4 py-2 text-sm font-medium transition",
                    "border border-white/10 bg-black/20 hover:bg-black/30 text-white/80",
                    creating ? "opacity-70" : "",
                  ].join(" ")}
                >
                  {creating ? "Saving..." : "Save draft"}
                </button>
                <button
                  type="button"
                  onClick={() => createPost("schedule")}
                  disabled={creating || Boolean(created) || !draft.trim() || !agentId || !pageId || !scheduledLocal}
                  className={[
                    "flex-1 rounded-xl px-4 py-2 text-sm font-medium transition",
                    "border border-white/10 bg-white/5 hover:bg-white/10",
                    creating ? "opacity-70" : "",
                  ].join(" ")}
                >
                  {creating ? "Saving..." : "Schedule"}
                </button>
                <button
                  type="button"
                  onClick={() => {if(window.confirm("Publish this reviewed content to Facebook now?"))void createPost("publish")}}
                  disabled={creating || Boolean(created) || !draft.trim() || !agentId || !pageId}
                  className={[
                    "flex-1 rounded-xl px-4 py-2 text-sm font-medium transition",
                    "border border-emerald-300/20 bg-emerald-300/10 hover:bg-emerald-300/15 text-emerald-50",
                    creating ? "opacity-70" : "",
                  ].join(" ")}
                >
                  {creating ? "Queueing..." : "Publish now"}
                </button>
              </div>
            </div>

            {media?.url && media.url.startsWith("/") ? (
              <div className="mt-3 text-xs text-amber-100/80">
                Note: this image URL is local to the backend. For real Facebook image posting, set
                `PUBLIC_BASE_URL` (or use S3 storage) so Facebook can fetch it.
              </div>
            ) : null}

            <div className="mt-3 text-xs text-white/45">
              Selected: {selectedAgent ? `${selectedAgent.name} (#${selectedAgent.id})` : "-"} on{" "}
              {selectedPage ? selectedPage.page_name || selectedPage.page_id : "-"}
            </div>
          </div>

          <div className="rounded-xl border border-white/10 bg-black/20 p-4">
            <div className="text-xs text-white/55">Media</div>
            {carouselMedia.length>1?<MediaPreview urls={carouselMedia.map(m=>m.url)} caption="Carousel preview"/>:null}
      {media?.url ? (
              // eslint-disable-next-line @next/next/no-img-element
              <img
                src={toAbsoluteUrl(media.url) || ""}
                alt="Generated media"
                className="mt-3 aspect-square w-full rounded-xl border border-white/10 object-cover"
              />
            ) : (
              <div className="mt-3 rounded-xl border border-white/10 bg-black/30 p-4 text-sm text-white/55">
                {suggestedMediaReq
                  ? "Generate an image to attach to this post."
                  : "Optional: render a template image from your text."} 
              </div>
            )}

            <div className="mt-3 space-y-2">
              <div className="text-[11px] text-white/55">Template</div>
              <div className="flex gap-2">
                <select
                  value={quoteTemplate}
                  onChange={(e) => setQuoteTemplate(e.target.value)}
                  className="flex-1 rounded-xl border border-white/10 bg-black/30 px-3 py-2 text-sm text-white outline-none focus:border-white/20"
                >
                  {quoteTemplates.map((t) => (
                    <option key={t.id} value={t.id}>
                      {t.label}
                    </option>
                  ))}
                </select>
                <button
                  type="button"
                  onClick={renderQuoteCard}
                  disabled={loading || !agentId || !(quoteText.trim() || draft.trim())}
                  className={[
                    "rounded-xl px-4 py-2 text-sm font-medium transition",
                    "border border-white/10 bg-white/5 hover:bg-white/10",
                    loading ? "opacity-70" : "",
                  ].join(" ")}
                >
                  {loading ? "..." : media?.url ? "Regenerate" : "Render"}
                </button>
              </div>
              <div className="text-[11px] text-white/55">
                Works for all templates. Auto uses the agent&apos;s allowed quote templates. Twitter Light/Dark renders a twitter-style card.
              </div>
              {carouselMedia.length > 0 ? <div className="text-xs text-white/65">{carouselMedia.length} carousel slides ready</div> : null}
            </div>

            <div className="mt-3 space-y-2">
              <label className="block text-[11px] text-white/55">
                Image text (used on the template)
                <textarea
                  value={quoteText}
                  onChange={(e) => setQuoteText(e.target.value)}
                  rows={4}
                  className="mt-1 w-full resize-none rounded-xl border border-white/10 bg-black/30 px-3 py-2 text-sm text-white outline-none focus:border-white/20"
                  placeholder="Type the text you want on the image..."
                />
              </label>
              <div className="grid grid-cols-1 gap-2 md:grid-cols-2">
                <label className="block text-[11px] text-white/55">
                  Attribution (optional)
                  <input
                    value={quoteAttribution}
                    onChange={(e) => setQuoteAttribution(e.target.value)}
                    className="mt-1 w-full rounded-xl border border-white/10 bg-black/30 px-3 py-2 text-sm text-white outline-none focus:border-white/20"
                    placeholder=""
                  />
                </label>
                <label className="block text-[11px] text-white/55">
                  Background prompt (optional)
                  <input
                    value={quoteBackgroundPrompt}
                    onChange={(e) => setQuoteBackgroundPrompt(e.target.value)}
                    className="mt-1 w-full rounded-xl border border-white/10 bg-black/30 px-3 py-2 text-sm text-white outline-none focus:border-white/20"
                    placeholder="moody close-up lion face, dramatic shadows..."
                  />
                </label>
              </div>
            </div>
            {out ? (
              <details className="mt-4">
                <summary className="cursor-pointer text-xs text-white/55">Raw output JSON</summary>
                <pre className="mt-2 max-h-[240px] overflow-auto rounded-xl border border-white/10 bg-black/30 p-3 text-[11px] text-white/70">
                  {JSON.stringify(out, null, 2)}
                </pre>
              </details>
            ) : null}
          </div>
        </div>
      </div>
    </div>
  );
}
