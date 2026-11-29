"""Authenticated UI acceptance against the disposable browser fixture."""
from __future__ import annotations

from datetime import datetime, timedelta
import json
import re
from zoneinfo import ZoneInfo

from playwright.sync_api import expect


DESTINATIONS = {
    "/dashboard": "Dashboard", "/agents": "Agents", "/pages": "Page Connections",
    "/topics": "Topics", "/studio": "Content Studio", "/comments": "Comments",
    "/scheduler": "Scheduler", "/activity": "Activity", "/analytics": "Analytics",
    "/engagement": "Engagement", "/browser": "Browser", "/account": "Account",
}
WIDTHS = (320, 360, 390, 768, 1024, 1440)


def assert_no_overflow(page, width: int, path: str) -> None:
    dimensions = page.evaluate("""() => ({viewport: document.documentElement.clientWidth,
        document: document.documentElement.scrollWidth, body: document.body.scrollWidth})""")
    assert dimensions["viewport"] <= width + 1, f"Expected a {width}px responsive viewport on {path}: {dimensions}"
    if max(dimensions["document"], dimensions["body"]) > dimensions["viewport"] + 1:
        offenders = page.evaluate("""width => Array.from(document.querySelectorAll('main *'))
            .filter(node => node.getBoundingClientRect().right > width + 1)
            .slice(0, 5).map(node => `${node.tagName} ${String(node.className).slice(0, 120)}`)""", dimensions["viewport"])
        raise AssertionError(f"Page overflows at {width}px on {path}: {dimensions}; {offenders}")


def visit(page, base: str, path: str, heading: str | None = None) -> None:
    response = page.goto(base + path, wait_until="load")
    assert response and response.ok, f"{path} returned HTTP {response.status if response else 'unavailable'}"
    assert page.url == base + path, f"Unexpected navigation from {path} to {page.url}"
    if heading:
        expect(page.get_by_role("main").get_by_role("heading", name=re.compile(heading, re.I)).first).to_be_visible()
    expect(page.get_by_role("main").get_by_role("heading", name="Something went wrong")).to_have_count(0)


def responsive(browser, base: str, state: dict) -> None:
    for width in WIDTHS:
        context = browser.new_context(viewport={"width": width, "height": 850}, storage_state=state,
                                      reduced_motion="reduce", device_scale_factor=1,
                                      is_mobile=width < 768, has_touch=width < 768)
        try:
            page = context.new_page()
            runtime_errors = []
            page.on("pageerror", lambda exc: runtime_errors.append(str(exc)))
            for path, heading in {**DESTINATIONS, "/agents/2": "Edit Private Agent 2",
                                  "/agents/new": "Agent Builder", "/pages/connect": "Connect"}.items():
                visit(page, base, path, heading)
                if path == "/studio":
                    page.get_by_role("button", name="Open post 20").click()
                    editor = page.get_by_role("article", name="Post 20 editor")
                    expect(editor.get_by_label("Caption")).to_be_editable()
                    expect(editor.get_by_role("img")).to_have_count(2)
                    expect(editor.get_by_role("button", name="Save and approve")).to_be_visible()
                elif path == "/comments":
                    expect(page.get_by_text("Fixture question about the first post.", exact=True)).to_be_visible()
                    expect(page.get_by_role("button", name=re.compile("Confirm (not replied|unsent)"))).to_be_visible()
                elif path == "/activity":
                    expect(page.get_by_role("button", name="Acknowledge alert").first).to_be_visible()
                    expect(page.get_by_role("button", name="Download CSV")).to_be_visible()
                elif path == "/scheduler":
                    page.get_by_role("button", name="Open post 21").click()
                    expect(page.get_by_label(re.compile("New publishing time", re.I))).to_be_editable()
                elif path == "/agents":
                    page.get_by_text("How agents work", exact=True).click()
                    step = page.get_by_text("Draft content", exact=True)
                    expect(step).to_be_visible()
                    assert step.evaluate("element => element.style.transform") == "", "Reduced motion triggered an inline workflow animation"
                assert_no_overflow(page, width, path)
            if width < 768:
                nav = page.get_by_role("navigation", name="Mobile navigation")
                expect(nav).to_be_visible()
                expect(page.get_by_role("navigation", name="Main navigation")).not_to_be_visible()
                for label in ("Dashboard", "Studio", "Comments", "Scheduler"):
                    size = nav.get_by_role("link", name=label).bounding_box()
                    assert size and size["height"] >= 44 and size["width"] >= 44, f"Small touch target: {label} at {width}px"
                more = nav.get_by_role("button", name="More")
                size = more.bounding_box()
                assert size and size["height"] >= 44 and size["width"] >= 44, f"Small More touch target at {width}px"
                more.focus()
                page.keyboard.press("Enter")
                drawer = page.get_by_role("dialog", name="Navigate")
                expect(drawer).to_be_visible()
                expect(drawer.get_by_role("navigation", name="All destinations").get_by_role("link")).to_have_count(len(DESTINATIONS))
                seconds = drawer.evaluate("el => parseFloat(getComputedStyle(el).animationDuration)")
                assert seconds <= 0.001, f"Reduced motion duration exceeds one millisecond: {seconds}"
                page.keyboard.press("Escape")
                expect(drawer).not_to_be_visible()
                expect(more).to_be_focused()
                more.click()
                drawer.get_by_role("link", name=re.compile("^Account")).click()
                page.wait_for_url("**/account")
                expect(drawer).not_to_be_visible()
            else:
                expect(page.get_by_role("navigation", name="Main navigation")).to_be_visible()
                expect(page.get_by_role("navigation", name="Mobile navigation")).not_to_be_visible()
            assert not runtime_errors, f"Unhandled browser errors at {width}px: {runtime_errors}"
            print(f"PASS: {width}px primary and settings views, no page overflow, navigation and accessibility controls", flush=True)
        finally:
            context.close()


def workflow(browser, base: str, state: dict) -> None:
    context = browser.new_context(viewport={"width": 390, "height": 850}, storage_state=state,
                                  accept_downloads=True, reduced_motion="reduce", timezone_id="America/Los_Angeles",
                                  is_mobile=True, has_touch=True)
    try:
        page = context.new_page()
        visit(page, base, "/studio", "Content Studio")
        page.keyboard.press("Tab")
        skip = page.get_by_role("link", name="Skip to content")
        expect(skip).to_be_focused()
        expect(skip).to_be_in_viewport()
        page.keyboard.press("Enter")
        assert page.evaluate("location.hash") == "#main-content"

        page.get_by_role("button", name="Open post 20").click()
        editor = page.get_by_role("article", name="Post 20 editor")
        images = editor.get_by_role("img")
        expect(images).to_have_count(2)
        for img in images.all():
            expect(img).to_be_visible()
            img.scroll_into_view_if_needed()
            page.wait_for_function("img => img.complete && img.naturalWidth > 0", arg=img.element_handle())
        expect(editor.get_by_text("Slide 1 of 2")).to_be_visible()
        expect(editor.get_by_text("Slide 2 of 2")).to_be_visible()
        caption = editor.get_by_label("Caption")
        caption.fill("")
        page.once("dialog", lambda dialog: dialog.dismiss())
        page.get_by_role("navigation", name="Mobile navigation").get_by_role("link", name="Dashboard").click()
        expect(editor).to_be_visible()
        assert page.url.endswith("/studio#main-content"), "Unsaved draft guard let navigation through"
        caption.fill("Fixture draft edited and saved automatically")
        expect(page.get_by_text(re.compile(r"^Draft saved\.?$"))).to_be_visible(timeout=10000)
        assert page.request.get(base + "/api/backend/posts/20").json()["content"] == "Fixture draft edited and saved automatically"
        page.reload()
        page.get_by_role("button", name="Open post 20").click()
        expect(caption).to_have_value("Fixture draft edited and saved automatically")
        scheduled = datetime.now(ZoneInfo("America/New_York")) + timedelta(days=3)
        editor.get_by_label(re.compile("New publishing time", re.I)).fill(scheduled.strftime("%Y-%m-%dT%H:%M"))
        editor.get_by_role("button", name="Save and schedule").click()
        expect(page.get_by_text(re.compile(r"^Post updated\.?$"))).to_be_visible()
        visit(page, base, "/scheduler", "Scheduler")
        page.get_by_role("button", name="Open post 20").click()
        expect(editor.get_by_label(re.compile("New publishing time", re.I))).to_have_value(scheduled.strftime("%Y-%m-%dT%H:%M"))
        page.once("dialog", lambda dialog: dialog.accept())
        with page.expect_response(lambda response: response.url.endswith("/api/backend/posts/20") and response.request.method == "PATCH"):
            editor.get_by_role("button", name="Cancel post").click()
        expect(page.get_by_text(re.compile(r"^Post updated\.?$"))).to_be_visible()
        assert page.request.get(base + "/api/backend/posts/20").json()["post_status"] == "canceled"
        page.get_by_role("button", name="Canceled", exact=True).click()
        page.get_by_role("button", name="Open post 20").click()
        editor.get_by_role("button", name="Reopen as draft").click()
        expect(page.get_by_text(re.compile(r"^Post updated\.?$"))).to_be_visible()
        assert page.request.get(base + "/api/backend/posts/20").json()["post_status"] == "draft"

        page.get_by_role("button", name="Needs attention", exact=True).click()
        page.get_by_role("button", name="Open post 22").click()
        expect(page.get_by_role("button", name="Confirm published")).to_be_disabled()
        page.get_by_label("I checked the Facebook Page").check()
        page.get_by_role("button", name=re.compile("Confirm (not published|unpublished)")).click()
        expect(page.get_by_text(re.compile(r"^Delivery reconciled\.?$"))).to_be_visible()
        assert page.request.get(base + "/api/backend/posts/22").json()["post_status"] == "draft"

        visit(page, base, "/studio", "Content Studio")
        page.get_by_label("Topic / Prompt").fill("Fixture publishing guide")
        page.get_by_role("button", name="Generate", exact=True).click()
        expect(page.get_by_placeholder("Generate a draft to start editing...")).to_have_value(re.compile("Fixture generation"))
        page.get_by_role("button", name="Save draft", exact=True).click()
        expect(page.get_by_text(re.compile("Created post #.*draft"))).to_be_visible()
        jobs = page.request.get(base + "/api/backend/jobs").json()["items"]
        assert jobs[0]["status"] == "succeeded"

        visit(page, base, "/comments", "Comments")
        reader = page.get_by_role("article").filter(has_text="Fixture question about the first post.")
        reader.get_by_role("button", name="Suggest reply").click()
        draft_reply = reader.get_by_label("Reply draft")
        expect(draft_reply).to_have_value("A deterministic reply suggestion.")
        draft_reply.fill("An edited fixture reply.")
        reader.get_by_role("button", name="Save draft").click()
        expect(reader.get_by_text("Reply draft saved.")).to_be_visible()
        saved = page.request.get(base + "/api/backend/comments").json()
        assert any(row["id"] == 25 and row["suggested_reply"] == "An edited fixture reply." for row in saved)
        page.get_by_label("I checked the Facebook conversation").check()
        page.get_by_role("button", name=re.compile("Confirm (not replied|unsent)")).click()
        expect(page.get_by_text("review · criticism", exact=True)).to_be_visible()
        assert any(row["id"] == 26 and row["reply_status"] == "review" for row in page.request.get(base + "/api/backend/comments").json())

        visit(page, base, "/activity", "Activity")
        expect(page.get_by_role("region", name="Content recommendations").get_by_text(re.compile("3 measured posts")).first).to_be_visible()
        page.get_by_role("region", name="Needs attention").get_by_role("button", name="Acknowledge alert").first.click()
        expect(page.get_by_text(re.compile(r"^Alert acknowledged\.?$"))).to_be_visible()
        today = datetime.now(ZoneInfo("America/New_York")).date()
        page.get_by_label("From date").fill((today - timedelta(days=3)).isoformat())
        page.get_by_label("Through date").fill(today.isoformat())
        with page.expect_download() as result:
            page.get_by_role("button", name="Download CSV").click()
        data = result.value.path().read_text(encoding="utf-8-sig")
        assert "Fixture Page 2" in data and "Fixture Page 1" not in data, "CSV must include only the signed-in account"
        page.get_by_role("link", name="View job").and_(page.locator(f"a[href='/activity/jobs/{jobs[0]['id']}']")).first.click()
        page.wait_for_url(f"**/activity/jobs/{jobs[0]['id']}")
        expect(page.get_by_role("region", name="Job result").get_by_text(re.compile("Fixture generation"))).to_be_visible()

        visit(page, base, "/agents/new", "Agent Builder")
        page.get_by_label(re.compile(r"^Agent name$", re.I)).fill("Browser fixture agent")
        expect(page.get_by_label("Page Connected")).to_have_value("2")
        with page.expect_response(lambda response: response.url.endswith("/api/backend/agents") and response.request.method == "POST") as created:
            page.get_by_role("button", name=re.compile(r"^Create agent$", re.I)).click()
        assert created.value.ok, f"Agent creation returned HTTP {created.value.status}"
        agent = created.value.json()
        assert agent["status"] == "paused" and agent["page_id"] == 2
        visit(page, base, f"/agents/{agent['id']}", "Edit Browser fixture agent")
        page.get_by_label(re.compile(r"^Agent name$", re.I)).fill("Updated fixture agent")
        with page.expect_response(lambda response: response.url.endswith(f"/api/backend/agents/{agent['id']}") and response.request.method == "PATCH") as updated:
            page.get_by_role("button", name="Save configuration").click()
        assert updated.value.ok, f"Agent settings update returned HTTP {updated.value.status}"
        assert updated.value.json()["status"] == "paused" and updated.value.json()["name"] == "Updated fixture agent"

        visit(page, base, "/account", "Account")
        page.get_by_label("Account timezone").fill("Europe/London")
        page.get_by_role("button", name="Save preferences").click()
        expect(page.get_by_text("Account preferences saved.", exact=True)).to_be_visible()
        assert page.request.get(base + "/api/backend/auth/me").json()["timezone"] == "Europe/London"
        print("PASS: carousel previews, draft autosave and reload, cross-timezone scheduling, cancellation and reopening, post/reply reconciliation, mock generation and save, alert acknowledgement, CSV scope, paused agent setup and account preferences", flush=True)

        visit(page, base, "/comments", "Comments")
        pattern = "**/api/backend/comments?*"
        page.route(pattern, lambda route: route.fulfill(status=503, json={"detail": "Fixture service outage"}))
        inbox = page.get_by_role("region", name="Comment inbox")
        inbox.get_by_role("button", name="Refresh").click()
        expect(inbox.get_by_role("alert")).to_contain_text(re.compile("Fixture service outage|503"))
        page.unroute(pattern)
        cdp = context.new_cdp_session(page)
        try:
            cdp.send("Network.enable")
            cdp.send("Network.emulateNetworkConditions", {
                "offline": False, "latency": 450, "downloadThroughput": 192000,
                "uploadThroughput": 64000,
            })
            inbox.get_by_role("button", name="Refresh").click()
            expect(inbox.get_by_role("status").filter(has_text="Loading comments")).to_be_visible()
            expect(inbox.get_by_role("alert")).to_have_count(0)
            expect(inbox.get_by_text("Fixture question about the first post.", exact=True)).to_be_visible()
        finally:
            cdp.detach()
        print("PASS: API failure surfaced and recovered with a loading state on a throttled connection", flush=True)
    finally:
        context.close()


def interaction_probe(browser, base: str, state: dict) -> None:
    """Measure a small scripted interaction sample, separately from Lighthouse."""
    context = browser.new_context(viewport={"width": 390, "height": 850}, storage_state=state, reduced_motion="reduce")
    try:
        page = context.new_page()
        page.add_init_script("""window.interactionSample = [];
            if (PerformanceObserver.supportedEntryTypes.includes('event')) {
              new PerformanceObserver(list => {
                for (const entry of list.getEntries()) {
                  if (entry.interactionId) window.interactionSample.push([entry.interactionId, entry.duration]);
                }
              }).observe({type: 'event', durationThreshold: 16});
            }""")
        cdp = context.new_cdp_session(page)
        cdp.send("Emulation.setCPUThrottlingRate", {"rate": 4})
        visit(page, base, "/studio", "Content Studio")
        page.get_by_role("button", name="More").click()
        expect(page.get_by_role("dialog", name="Navigate")).to_be_visible()
        page.keyboard.press("Escape")
        page.get_by_role("button", name="Published", exact=True).click()
        page.get_by_role("button", name="Open post 23").click()
        expect(page.get_by_role("article", name="Post 23 editor")).to_be_visible()
        interactions = page.evaluate("""() => new Promise(resolve => {
            requestAnimationFrame(() => requestAnimationFrame(() => resolve(window.interactionSample)));
        })""")
        by_id = {}
        for key, duration in interactions:
            by_id[key] = max(by_id.get(key, 0), duration)
        print("INTERACTION SAMPLE " + json.dumps({"viewport_px": 390, "cpu_slowdown": 4,
              "count_at_or_above_16_ms": len(by_id), "longest_reported_ms": max(by_id.values(), default=None)}), flush=True)
    finally:
        context.close()
