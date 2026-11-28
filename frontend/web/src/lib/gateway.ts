import "server-only";
import { createHmac, createHash } from "node:crypto";

export function gatewayHeaders(method: string, path: string, cookie = "", client = "server-render"): Record<string, string> {
  const secret = process.env.PROXY_SHARED_SECRET;
  if (!secret) return {};
  const stamp = String(Math.floor(Date.now() / 1000));
  const identity = createHash("sha256").update(`${client}\n${cookie}`).digest("hex");
  const signature = createHmac("sha256", secret).update([stamp, method, path, identity].join("\n")).digest("hex");
  return { "x-agentic-timestamp": stamp, "x-agentic-client": identity, "x-agentic-signature": signature };
}
