# Browser verification and performance

Build `frontend/web` with `npm ci` and `npm run build`. From the repository root with the backend dependencies installed, run:

```text
python -m backend.tests.browser_smoke --lighthouse
```

The harness starts Next.js in production mode and FastAPI on temporary loopback ports. It creates a fresh SQLite database, a signed gateway, two separate accounts, private images, and delivery and analytics fixtures. It uses a deterministic text provider and leaves automation disabled. Playwright uses installed Microsoft Edge on Windows or its bundled Chromium. Add `--web-dir PATH` to test a separately staged production build. On a machine without Edge, install the test browser with `python -m playwright install chromium`.

The smoke test checks the main screens and setup forms at 320, 360, 390, 768, 1024, and 1440 pixels. It checks keyboard navigation, reduced motion, media access, account isolation, and session expiry. Its 390-pixel scenario follows data from the browser through the proxy and API into the fixture database, including draft autosave, schedule conversion across timezones, delivery reconciliation, job results, agent setup, and CSV export. It also checks the UI's error and loading states with a simulated outage and a throttled connection.

Lighthouse 13.6.0 uses an authenticated fixture cookie and mobile emulation for Dashboard, Studio, and Comments. The harness confirms each run stays on the requested private route and prints only the summary metrics. The Playwright interaction sample uses a 390-pixel viewport, 4× CPU slowdown, and Event Timing to report the longest captured duration from a small set of scripted interactions.

Field Core Web Vitals require representative production traffic and the 75th percentile of page loads. The good thresholds are LCP at or below 2.5 seconds, INP at or below 200 milliseconds, and CLS at or below 0.1. Lighthouse navigation reports total blocking time, and the Playwright sample covers specific lab interactions. [Web Vitals measurement guidance](https://web.dev/articles/vitals)
