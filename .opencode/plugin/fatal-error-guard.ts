import { classifyEvent } from "../classify.ts";
import type { AnyEvent } from "../classify.ts";
import type { Plugin } from "@opencode/plugin/promise/plugin";
import { writeFileSync } from "node:fs";

// .ts extension REQUIRED for Node type stripping

// Total: every input yields a string, so the marker is always well-formed
export function messageOf(error: unknown): string {
  if (typeof error === "string") return error;
  if (!error || typeof error !== "object") return "unknown";
  try {
    const data = (error as any).data ?? error;
    const message =
      typeof data?.message === "string" ? data.message.trim() : "";
    const body =
      typeof data?.responseBody === "string" ? data.responseBody.trim() : "";
    const body2 =
      typeof data?.responseBody === "string"
        ? ""
        : typeof (error as any).response?.body === "string"
          ? (error as any).response.body.trim()
          : typeof data?.response?.body === "string"
            ? data.response.body.trim()
            : "";
    const b = body || body2;
    if (message && b) return `${message} | ${b}`;
    if (message) return message;
    if (b) return b;
    try {
      return JSON.stringify(error) ?? "unknown";
    } catch {
      return "unknown";
    }
  } catch {
    return "unknown";
  }
}

const plugin: Plugin = {
  id: "fatal-error-guard",
  async setup(context) {
    const controller = new AbortController();
    const candidate = context as any;
    const v2Subscribe = candidate?.event?.subscribe;
    const v1Subscribe = candidate?.client?.event?.subscribe;
    const isV2 = typeof v2Subscribe === "function";
    const isV1 = typeof v1Subscribe === "function";
    const subscribe = isV2 ? v2Subscribe : isV1 ? v1Subscribe : undefined;
    const api = isV2
      ? "context.event.subscribe (v2)"
      : isV1
        ? "context.client.event.subscribe (v1)"
        : "no supported subscribe API";
    const shape = (() => {
      try {
        return Object.keys(candidate ?? {}).join(", ") || "none";
      } catch {
        return "unavailable";
      }
    })();
    const types = `context.event.subscribe=${typeof v2Subscribe}, context.client.event.subscribe=${typeof v1Subscribe}`;
    const setupError = (detail: string, cause?: unknown) => {
      const error = new Error(
        `fatal-error-guard: incompatible plugin context (keys: ${shape}; ${types}; selected: ${api}). ${detail} Expected v2 context.event.subscribe() to return an AsyncIterable or v1 context.client.event.subscribe() to return { stream: AsyncIterable }; fatal handling is not installed.`,
        cause === undefined ? undefined : { cause },
      );
      console.error(error.message);
      return error;
    };

    if (!subscribe)
      throw setupError("No usable event subscription API was found.");

    let result: unknown;
    try {
      result = await subscribe.call(
        isV2 ? candidate.event : candidate.client.event,
        {
          signal: controller.signal,
        },
      );
    } catch (error) {
      throw setupError("Event subscription failed.", error);
    }
    const stream = isV2 ? result : (result as any)?.stream;
    if (typeof stream?.[Symbol.asyncIterator] !== "function") {
      throw setupError(
        isV2
          ? "The v2 subscription result is not an AsyncIterable."
          : "The v1 subscription result does not contain an AsyncIterable stream.",
      );
    }

    void (async () => {
      for await (const event of stream) {
        const hit = classifyEvent(event as AnyEvent, {
          model: process.env.MODEL,
        });
        if (!hit) continue;

        const message = messageOf(hit.error);
        console.error(`fatal provider error (${hit.reason}): ${message}`);

        const e = event as any;
        const props = e.properties ?? e.data;
        const sessionID =
          props?.sessionID ?? e?.properties?.sessionID ?? "unknown";

        const marker = {
          reason: hit.reason,
          model: process.env.MODEL ?? "unknown",
          provider: hit.provider ?? "unknown",
          sessionID,
          error: hit.error ?? null,
          message,
          stage: process.env.OPENCODE_FATAL_STAGE ?? "unknown",
          at: new Date().toISOString(),
        };

        const path = `${process.env.RUNNER_TEMP ?? "/tmp"}/opencode-fatal.json`;
        try {
          writeFileSync(path, JSON.stringify(marker));
        } finally {
          process.exit(1);
        }
      }
    })().catch((e) =>
      console.error("fatal-error-guard: event stream failed:", String(e)),
    );
    return async () => controller.abort();
  },
};

export default plugin;
