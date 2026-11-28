"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { TopBar } from "@/components/TopBar";
import { apiPostJson } from "@/lib/api";

type DiscoveredPage = {
  page_id: string;
  page_name?: string | null;
};

type DiscoveredGroup = {
  group_id: string;
  group_name?: string | null;
  privacy?: string | null;
  administrator?: boolean | null;
};

export default function ConnectPage() {
  const router = useRouter();
  const userId = Number(process.env.NEXT_PUBLIC_DEMO_USER_ID || 1);

  const [mode, setMode] = useState<"discover" | "manual">("discover");

  const [pageId, setPageId] = useState("");
  const [token, setToken] = useState("");
  const [pageName, setPageName] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [warn, setWarn] = useState<string | null>(null);

  const [userToken, setUserToken] = useState("");
  const [discovering, setDiscovering] = useState(false);
  const [discoveredPages, setDiscoveredPages] = useState<DiscoveredPage[]>([]);
  const [discoveredGroups, setDiscoveredGroups] = useState<DiscoveredGroup[]>([]);
  const [selectedPages, setSelectedPages] = useState<Record<string, boolean>>({});
  const [selectedGroups, setSelectedGroups] = useState<Record<string, boolean>>({});

  async function submit() {
    setErr(null);
    setWarn(null);
    if (!pageId.trim()) {
      setErr("Facebook Page ID is required.");
      return;
    }
    if (!token.trim()) {
      setErr("Access Token is required.");
      return;
    }

    setSubmitting(true);
    try {
      await apiPostJson("/pages/connect", {
        user_id: userId,
        platform: "facebook",
        page_id: pageId.trim(),
        access_token: token.trim(),
        page_name: pageName.trim() || null,
      });
      router.push("/pages");
      router.refresh();
    } catch (e: unknown) {
      const msg =
        e && typeof e === "object" && "message" in e
          ? String((e as { message: unknown }).message)
          : null;
      setErr(msg || "Failed to connect page");
    } finally {
      setSubmitting(false);
    }
  }

  async function discover() {
    setErr(null);
    setWarn(null);
    if (!userToken.trim()) {
      setErr("User Access Token is required to discover pages and groups.");
      return;
    }

    setDiscovering(true);
    try {
      const tokenVal = userToken.trim();

      const [pagesResult, groupsResult] = await Promise.allSettled([
        apiPostJson<{ pages: DiscoveredPage[] }>("/pages/facebook/discover", {
          user_access_token: tokenVal,
        }),
        apiPostJson<{ groups: DiscoveredGroup[] }>("/pages/facebook/discover-groups", {
          user_access_token: tokenVal,
        }),
      ]);

      const pagesOk = pagesResult.status === "fulfilled";
      const groupsOk = groupsResult.status === "fulfilled";

      if (!pagesOk && !groupsOk) {
        const msg =
          pagesResult.status === "rejected" && pagesResult.reason && typeof pagesResult.reason === "object" && "message" in pagesResult.reason
            ? String((pagesResult.reason as { message: unknown }).message)
            : null;
        setErr(msg || "Failed to discover pages and groups");
        return;
      }

      if (pagesOk) {
        const pages = pagesResult.value.pages || [];
        setDiscoveredPages(pages);
        const next: Record<string, boolean> = {};
        for (const p of pages) next[p.page_id] = true;
        setSelectedPages(next);
      } else {
        setDiscoveredPages([]);
        setSelectedPages({});
      }

      if (groupsOk) {
        const groups = groupsResult.value.groups || [];
        setDiscoveredGroups(groups);
        const next: Record<string, boolean> = {};
        for (const g of groups) next[g.group_id] = true;
        setSelectedGroups(next);
      } else {
        setDiscoveredGroups([]);
        setSelectedGroups({});
      }

      const warnings: string[] = [];
      if (!pagesOk) warnings.push("Pages discovery failed (token may be missing `pages_show_list` or similar permissions).");
      if (!groupsOk) warnings.push("Groups discovery failed (token may be missing `groups_access_member_info` or the API may not return groups for this user).");
      if (warnings.length) setWarn(warnings.join(" "));
    } catch (e: unknown) {
      const msg =
        e && typeof e === "object" && "message" in e
          ? String((e as { message: unknown }).message)
          : null;
      setErr(msg || "Failed to discover pages and groups");
    } finally {
      setDiscovering(false);
    }
  }

  async function connectSelected() {
    setErr(null);
    setWarn(null);
    if (!userToken.trim()) {
      setErr("User Access Token is required.");
      return;
    }

    const pageIds = Object.entries(selectedPages)
      .filter(([, v]) => v)
      .map(([k]) => k);

    const groupIds = Object.entries(selectedGroups)
      .filter(([, v]) => v)
      .map(([k]) => k);

    if (pageIds.length === 0 && groupIds.length === 0) {
      setErr("Select at least one page or group to connect.");
      return;
    }

    setSubmitting(true);
    try {
      const tokenVal = userToken.trim();

      if (pageIds.length) {
        await apiPostJson("/pages/facebook/connect-from-user-token", {
          user_id: userId,
          user_access_token: tokenVal,
          page_ids: pageIds,
        });
      }

      if (groupIds.length) {
        await apiPostJson("/pages/facebook/connect-groups-from-user-token", {
          user_id: userId,
          user_access_token: tokenVal,
          group_ids: groupIds,
        });
      }
      router.push("/pages");
      router.refresh();
    } catch (e: unknown) {
      const msg =
        e && typeof e === "object" && "message" in e
          ? String((e as { message: unknown }).message)
          : null;
      setErr(msg || "Failed to connect pages/groups");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="space-y-7">
      <TopBar
        title="Connect Facebook Pages & Groups"
        right={
          <Link
            href="/pages"
            className="inline-flex items-center justify-center rounded-xl border border-white/10 bg-white/5 px-4 py-2 text-sm font-medium transition hover:bg-white/10"
          >
            Back
          </Link>
        }
      />

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-[420px_1fr]">
        <div className="rounded-2xl border border-white/10 bg-white/5 p-5">
          <div className="flex items-center justify-between">
            <div className="text-sm text-white/65">Connection Method</div>
            <div className="inline-flex rounded-xl border border-white/10 bg-black/20 p-1 text-xs">
              <button
                type="button"
                onClick={() => setMode("discover")}
                className={[
                  "rounded-lg px-3 py-1 transition",
                  mode === "discover" ? "bg-white/10 text-white" : "text-white/65 hover:text-white",
                ].join(" ")}
              >
                Discover Pages & Groups
              </button>
              <button
                type="button"
                onClick={() => setMode("manual")}
                className={[
                  "rounded-lg px-3 py-1 transition",
                  mode === "manual" ? "bg-white/10 text-white" : "text-white/65 hover:text-white",
                ].join(" ")}
              >
                Manual
              </button>
            </div>
          </div>

          <div className="mt-4 space-y-3">
            {mode === "discover" ? (
              <>
                <label className="block text-xs text-white/60">
                  User Access Token
                  <textarea
                    value={userToken}
                    onChange={(e) => setUserToken(e.target.value)}
                    rows={4}
                    className="mt-1 w-full resize-none rounded-xl border border-white/10 bg-black/20 px-3 py-2 text-sm text-white outline-none focus:border-white/20"
                    placeholder="EAAB..."
                  />
                </label>

                <div className="flex gap-2">
                  <button
                    type="button"
                    onClick={discover}
                    disabled={discovering}
                    className={[
                      "flex-1 rounded-xl px-4 py-2 text-sm font-medium transition",
                      "border border-white/10 bg-white/5 hover:bg-white/10",
                      discovering ? "opacity-70" : "",
                    ].join(" ")}
                  >
                    {discovering ? "Fetching..." : "Fetch My Pages & Groups"}
                  </button>
                  <button
                    type="button"
                    onClick={connectSelected}
                    disabled={submitting || (discoveredPages.length === 0 && discoveredGroups.length === 0)}
                    className={[
                      "flex-1 rounded-xl px-4 py-2 text-sm font-medium transition",
                      "border border-white/10 bg-white/5 hover:bg-white/10",
                      submitting || (discoveredPages.length === 0 && discoveredGroups.length === 0) ? "opacity-70" : "",
                    ].join(" ")}
                  >
                    {submitting ? "Connecting..." : "Connect Selected"}
                  </button>
                </div>

                {discoveredPages.length ? (
                  <div className="rounded-xl border border-white/10 bg-black/20 p-3">
                    <div className="text-xs text-white/60">Pages Found</div>
                    <div className="mt-2 space-y-2">
                      {discoveredPages.map((p) => (
                        <label key={p.page_id} className="flex items-start gap-2 text-sm text-white/80">
                          <input
                            type="checkbox"
                            checked={!!selectedPages[p.page_id]}
                            onChange={(e) =>
                              setSelectedPages((s) => ({
                                ...s,
                                [p.page_id]: e.target.checked,
                              }))
                            }
                            className="mt-1 h-4 w-4 rounded border-white/20 bg-black/20"
                          />
                          <div className="min-w-0">
                            <div className="truncate">{p.page_name || p.page_id}</div>
                            <div className="truncate text-xs text-white/55">{p.page_id}</div>
                          </div>
                        </label>
                      ))}
                    </div>
                  </div>
                ) : null}

                {discoveredGroups.length ? (
                  <div className="rounded-xl border border-white/10 bg-black/20 p-3">
                    <div className="text-xs text-white/60">Groups Found</div>
                    <div className="mt-2 space-y-2">
                      {discoveredGroups.map((g) => (
                        <label key={g.group_id} className="flex items-start gap-2 text-sm text-white/80">
                          <input
                            type="checkbox"
                            checked={!!selectedGroups[g.group_id]}
                            onChange={(e) =>
                              setSelectedGroups((s) => ({
                                ...s,
                                [g.group_id]: e.target.checked,
                              }))
                            }
                            className="mt-1 h-4 w-4 rounded border-white/20 bg-black/20"
                          />
                          <div className="min-w-0">
                            <div className="truncate">{g.group_name || g.group_id}</div>
                            <div className="truncate text-xs text-white/55">
                              {g.group_id}
                              {g.privacy ? ` • ${g.privacy}` : ""}
                              {g.administrator ? " • admin" : ""}
                            </div>
                          </div>
                        </label>
                      ))}
                    </div>
                  </div>
                ) : null}
              </>
            ) : (
              <>
                <label className="block text-xs text-white/60">
                  Facebook Page ID
                  <input
                    value={pageId}
                    onChange={(e) => setPageId(e.target.value)}
                    className="mt-1 w-full rounded-xl border border-white/10 bg-black/20 px-3 py-2 text-sm text-white outline-none focus:border-white/20"
                    placeholder="123456789012345"
                  />
                </label>
                <label className="block text-xs text-white/60">
                  Page Access Token
                  <textarea
                    value={token}
                    onChange={(e) => setToken(e.target.value)}
                    rows={4}
                    className="mt-1 w-full resize-none rounded-xl border border-white/10 bg-black/20 px-3 py-2 text-sm text-white outline-none focus:border-white/20"
                    placeholder="EAAB..."
                  />
                </label>
                <label className="block text-xs text-white/60">
                  Page Name (optional)
                  <input
                    value={pageName}
                    onChange={(e) => setPageName(e.target.value)}
                    className="mt-1 w-full rounded-xl border border-white/10 bg-black/20 px-3 py-2 text-sm text-white outline-none focus:border-white/20"
                    placeholder="My Facebook Page"
                  />
                </label>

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
                  {submitting ? "Connecting..." : "Connect Page"}
                </button>
              </>
            )}

            {warn ? <div className="text-xs text-amber-200">{warn}</div> : null}
            {err ? <div className="text-xs text-rose-200">{err}</div> : null}
          </div>
        </div>

        <div className="rounded-2xl border border-white/10 bg-white/5 p-5">
          <div className="text-sm text-white/65">Notes</div>
          <div className="mt-4 space-y-3 text-sm text-white/70">
            <div className="rounded-xl border border-white/10 bg-black/20 p-3">
              Pages are connected using a Page ID plus a Page access token. Groups are connected
              using a Group ID and the same user access token you paste here (there is no separate
              Group access token).
            </div>
            <div className="rounded-xl border border-white/10 bg-black/20 p-3">
              Group posting/sharing may require additional Meta permissions and app review. After connecting,
              use the Groups probe endpoints to see the exact Graph API error for your token/app status.
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
