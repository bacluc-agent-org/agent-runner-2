import { classifyEvent } from "../classify.ts";
import plugin, { messageOf } from "./fatal-error-guard.ts";
import assert from "node:assert/strict";
import {
  existsSync,
  mkdirSync,
  mkdtempSync,
  readFileSync,
  rmSync,
} from "node:fs";
import { tmpdir } from "node:os";
import test from "node:test";

const freshTemp = (name) => mkdtempSync(`${tmpdir()}/fatal-guard-${name}-`);

const mockExit = () => {
  const original = process.exit;
  let code = null;
  process.exit = (value) => {
    code = value;
    throw new Error("exit");
  };
  return {
    get code() {
      return code;
    },
    restore: () => {
      process.exit = original;
    },
  };
};

const captureConsoleError = async (fn) => {
  const original = console.error;
  const messages = [];
  console.error = (...args) => messages.push(args.join(" "));
  try {
    await fn();
  } finally {
    console.error = original;
  }
  return messages.join("\n");
};

const v1Stream = (events) => ({
  async *[Symbol.asyncIterator]() {
    yield* events;
  },
});

const apiErr = (statusCode, message = "", responseBody = "") => ({
  name: "APIError",
  data: { message, statusCode, isRetryable: false, responseBody },
});

const v2err = (statusCode, message = "", responseBody = "") => ({
  name: "APIError",
  data: { message, statusCode, isRetryable: false, responseBody },
});

const sessionStructuredError = {
  name: "SessionStructuredError",
  data: {
    message: "Output length exceeded the allowed limit",
    responseBody: "limit 5000 bytes",
  },
};

test("402 APIError → balance", () => {
  const hit = classifyEvent(
    { type: "session.error", properties: { error: apiErr(402) } },
    {},
  );
  assert.equal(hit?.reason, "balance");
});

test("insufficient balance message → balance", () => {
  const hit = classifyEvent(
    {
      type: "session.error",
      properties: { error: apiErr(undefined, "Insufficient balance") },
    },
    {},
  );
  assert.equal(hit?.reason, "balance");
});

test("401 APIError → auth", () => {
  const hit = classifyEvent(
    { type: "session.error", properties: { error: apiErr(401) } },
    {},
  );
  assert.equal(hit?.reason, "auth");
});

test("ProviderAuthError → auth", () => {
  const hit = classifyEvent(
    {
      type: "session.error",
      properties: {
        error: {
          name: "ProviderAuthError",
          data: { providerID: "p", message: "bad key" },
        },
      },
    },
    {},
  );
  assert.equal(hit?.reason, "auth");
  assert.equal(hit?.provider, "p");
});

test("404 APIError → model_unavailable", () => {
  const hit = classifyEvent(
    { type: "session.error", properties: { error: apiErr(404) } },
    {},
  );
  assert.equal(hit?.reason, "model_unavailable");
});

test("model not found message → model_unavailable", () => {
  const hit = classifyEvent(
    {
      type: "session.error",
      properties: { error: apiErr(undefined, "model not found") },
    },
    {},
  );
  assert.equal(hit?.reason, "model_unavailable");
});

test("retry attempt:5 → retry_limit", () => {
  const hit = classifyEvent(
    {
      type: "session.status",
      properties: {
        sessionID: "s",
        status: { type: "retry", attempt: 5, message: "x", next: 1 },
      },
    },
    {},
  );
  assert.equal(hit?.reason, "retry_limit");
});

test("retry attempt:1 (single 429) → null", () => {
  const hit = classifyEvent(
    {
      type: "session.status",
      properties: {
        sessionID: "s",
        status: { type: "retry", attempt: 1, message: "x", next: 1 },
      },
    },
    {},
  );
  assert.equal(hit, null);
});

test("retry with action.reason account_rate_limit → balance", () => {
  const hit = classifyEvent(
    {
      type: "session.status",
      properties: {
        sessionID: "s",
        status: {
          type: "retry",
          attempt: 1,
          message: "weekly usage limit reached",
          next: 1789344000870,
          action: { reason: "account_rate_limit" },
        },
      },
    },
    {},
  );
  assert.equal(hit?.reason, "balance");
});

test("retry message usage limit / available balance → balance", () => {
  const hit = classifyEvent(
    {
      type: "session.status",
      properties: {
        sessionID: "s",
        status: {
          type: "retry",
          attempt: 1,
          message:
            "Weekly usage limit reached. To continue using this model now, enable usage from your available balance",
          next: 1789344000870,
        },
      },
    },
    {},
  );
  assert.equal(hit?.reason, "balance");
});

test("UnknownError model not found → model_unavailable", () => {
  const hit = classifyEvent(
    {
      type: "session.error",
      properties: {
        error: {
          name: "UnknownError",
          data: {
            message: "Model not found: opencode-go-openai/nonexistent-model.",
          },
        },
      },
    },
    {},
  );
  assert.equal(hit?.reason, "model_unavailable");
});

test("single 429 retry with generic message → null", () => {
  const hit = classifyEvent(
    {
      type: "session.status",
      properties: {
        sessionID: "s",
        status: {
          type: "retry",
          attempt: 1,
          message: "rate limit exceeded, try again later",
          next: 1000,
        },
      },
    },
    {},
  );
  assert.equal(hit, null);
});

test("plain text / UnknownError → null", () => {
  assert.equal(
    classifyEvent(
      {
        type: "session.error",
        properties: { error: { name: "UnknownError", data: { message: "x" } } },
      },
      {},
    ),
    null,
  );
  assert.equal(
    classifyEvent({ type: "message.part.updated", properties: {} }, {}),
    null,
  );
});

test("messageOf: plain string message → verbatim", () => {
  assert.equal(
    messageOf(
      "Weekly usage limit reached. To continue using this model now, enable usage from your available balance",
    ),
    "Weekly usage limit reached. To continue using this model now, enable usage from your available balance",
  );
});

test("messageOf: APIError data.message → message", () => {
  assert.equal(
    messageOf(apiErr(402, "Insufficient balance")),
    "Insufficient balance",
  );
});

test("messageOf: non-object → unknown", () => {
  assert.equal(messageOf(null), "unknown");
});

test("messageOf: SessionStructuredError → message from data", () => {
  assert.equal(
    messageOf(sessionStructuredError),
    "Output length exceeded the allowed limit | limit 5000 bytes",
  );
});

test("v2 classify: session.execution.failed 402 → balance", () => {
  const hit = classifyEvent(
    {
      type: "session.execution.failed",
      data: { error: v2err(402, "Insufficient balance") },
    },
    {},
  );
  assert.equal(hit?.reason, "balance");
});

test("v2 classify: session.execution.failed provider.auth → auth with provider", () => {
  const hit = classifyEvent(
    {
      type: "session.execution.failed",
      data: { error: { name: "provider.auth", data: { providerID: "p" } } },
    },
    {},
  );
  assert.equal(hit?.reason, "auth");
  assert.equal(hit?.provider, "p");
});

test("v2 classify: session.execution.failed 401 → auth", () => {
  const hit = classifyEvent(
    { type: "session.execution.failed", data: { error: v2err(401) } },
    {},
  );
  assert.equal(hit?.reason, "auth");
});

test("v2 classify: session.execution.failed 403 → auth", () => {
  const hit = classifyEvent(
    { type: "session.execution.failed", data: { error: v2err(403) } },
    {},
  );
  assert.equal(hit?.reason, "auth");
});

test("v2 classify: session.execution.failed 404 → model_unavailable", () => {
  const hit = classifyEvent(
    { type: "session.execution.failed", data: { error: v2err(404) } },
    {},
  );
  assert.equal(hit?.reason, "model_unavailable");
});

test("v2 classify: session.execution.failed message-based → balance", () => {
  const hit = classifyEvent(
    {
      type: "session.execution.failed",
      data: { error: v2err(undefined, "insufficient credit") },
    },
    {},
  );
  assert.equal(hit?.reason, "balance");
});

test("v2 classify: session.execution.failed fallback reason → model_unavailable", () => {
  const hit = classifyEvent(
    {
      type: "session.execution.failed",
      data: { reason: "model not available", message: "" },
    },
    {},
  );
  assert.equal(hit?.reason, "model_unavailable");
});

test("v2 classify: session.step.failed reason → balance", () => {
  const hit = classifyEvent(
    {
      type: "session.step.failed",
      data: { reason: "Insufficient balance" },
    },
    {},
  );
  assert.equal(hit?.reason, "balance");
});

test("v2 classify: session.step.failed message → balance", () => {
  const hit = classifyEvent(
    {
      type: "session.step.failed",
      data: { message: "out of credits" },
    },
    {},
  );
  assert.equal(hit?.reason, "balance");
});

test("plugin setup v2: subscribe captures options.signal, exits on fatal", async () => {
  const tmp = freshTemp("v2-fatal");
  const markerPath = `${tmp}/opencode-fatal.json`;
  const originalTemp = process.env.RUNNER_TEMP;
  process.env.RUNNER_TEMP = tmp;
  const exit = mockExit();
  let cleanup;
  let signal;
  try {
    mkdirSync(tmp, { recursive: true });
    cleanup = await plugin.setup({
      event: {
        async *subscribe(options) {
          signal = options.signal;
          await Promise.resolve();
          yield {
            type: "session.error",
            data: {
              error: apiErr(402, "Insufficient balance"),
              sessionID: "s1",
            },
          };
          if (signal.aborted) return;
        },
      },
    });
    await new Promise((r) => setTimeout(r, 10));
  } catch (e) {
    assert.equal(e.message, "exit");
  } finally {
    cleanup?.();
    exit.restore();
    process.env.RUNNER_TEMP = originalTemp;
  }
  assert.equal(exit.code, 1);
  assert.ok(signal);
  const marker = JSON.parse(readFileSync(markerPath, "utf8"));
  assert.equal(marker.reason, "balance");
  assert.equal(marker.message, "Insufficient balance");
  assert.equal(marker.sessionID, "s1");
  rmSync(tmp, { recursive: true, force: true });
});

test("plugin setup v2: benign event does not exit", async () => {
  const tmp = freshTemp("v2-benign");
  const markerPath = `${tmp}/opencode-fatal.json`;
  const originalTemp = process.env.RUNNER_TEMP;
  process.env.RUNNER_TEMP = tmp;
  const exit = mockExit();
  let cleanup;
  try {
    cleanup = await plugin.setup({
      event: {
        async *subscribe({ signal }) {
          yield { type: "message.part.updated", data: {} };
        },
      },
    });
    await new Promise((r) => setTimeout(r, 10));
  } finally {
    cleanup?.();
    exit.restore();
    process.env.RUNNER_TEMP = originalTemp;
  }
  assert.equal(exit.code, null);
  const markerExists = existsSync(markerPath);
  rmSync(tmp, { recursive: true, force: true });
  assert.equal(markerExists, false);
});

test("plugin setup v1: client.event.subscribe {stream} exits on fatal", async () => {
  const tmp = freshTemp("v1-fatal");
  const markerPath = `${tmp}/opencode-fatal.json`;
  const originalTemp = process.env.RUNNER_TEMP;
  process.env.RUNNER_TEMP = tmp;
  const exit = mockExit();
  let cleanup;
  try {
    cleanup = await plugin.setup({
      client: {
        event: {
          subscribe: async () => ({
            stream: v1Stream([
              {
                type: "session.error",
                properties: { error: apiErr(401, "bad key"), sessionID: "s2" },
              },
            ]),
          }),
        },
      },
    });
    await new Promise((resolve) => setTimeout(resolve, 10));
  } catch (error) {
    assert.equal(error.message, "exit");
  } finally {
    cleanup?.();
    exit.restore();
    process.env.RUNNER_TEMP = originalTemp;
  }
  assert.equal(exit.code, 1);
  const marker = JSON.parse(readFileSync(markerPath, "utf8"));
  assert.equal(marker.reason, "auth");
  assert.equal(marker.message, "bad key");
  assert.equal(marker.sessionID, "s2");
  rmSync(tmp, { recursive: true, force: true });
});

test("plugin setup v1: benign event does not exit", async () => {
  const tmp = freshTemp("v1-benign");
  const originalTemp = process.env.RUNNER_TEMP;
  process.env.RUNNER_TEMP = tmp;
  const exit = mockExit();
  let cleanup;
  try {
    cleanup = await plugin.setup({
      client: {
        event: {
          subscribe: async () => ({
            stream: v1Stream([
              { type: "message.part.updated", properties: {} },
            ]),
          }),
        },
      },
    });
    await new Promise((resolve) => setTimeout(resolve, 10));
  } finally {
    cleanup?.();
    exit.restore();
    process.env.RUNNER_TEMP = originalTemp;
    assert.equal(exit.code, null);
    assert.throws(() => readFileSync(`${tmp}/opencode-fatal.json`));
    rmSync(tmp, { recursive: true, force: true });
  }
});

test("plugin setup: missing event API fails with a diagnostic", async () => {
  let error;
  const diagnostic = await captureConsoleError(async () => {
    await assert.rejects(
      () => plugin.setup({}),
      (caught) => {
        error = caught;
        return /fatal handling is not installed/.test(caught.message);
      },
    );
  });
  assert.match(diagnostic, /fatal-error-guard/);
  assert.match(diagnostic, /context\.event\.subscribe/);
  assert.match(error.message, /expected v2/i);
});

test("plugin setup: incompatible event object fails with a diagnostic", async () => {
  const diagnostic = await captureConsoleError(async () => {
    await assert.rejects(
      () => plugin.setup({ event: { subscribe: "nope" } }),
      /No usable event subscription API was found/,
    );
  });
  assert.match(diagnostic, /fatal-error-guard/);
  assert.match(diagnostic, /fatal handling is not installed/);
});

test("plugin setup: v2 subscription result is not an AsyncIterable", async () => {
  const diagnostic = await captureConsoleError(async () => {
    await assert.rejects(
      () => plugin.setup({ event: { subscribe: async () => ({}) } }),
      /v2 subscription result is not an AsyncIterable/,
    );
  });
  assert.match(diagnostic, /fatal handling is not installed/);
});

test("plugin setup: v1 subscription result missing AsyncIterable stream fails setup", async () => {
  const diagnostic = await captureConsoleError(async () => {
    await assert.rejects(
      () =>
        plugin.setup({
          client: { event: { subscribe: async () => ({ stream: {} }) } },
        }),
      /v1 subscription result does not contain an AsyncIterable stream/,
    );
  });
  assert.match(diagnostic, /fatal handling is not installed/);
});
