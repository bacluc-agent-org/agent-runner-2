import assert from "node:assert/strict";
import { mkdtempSync, writeFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import {
  isDenied,
  loadDenyPatterns,
  resolveModel,
  selectModel,
} from "./select-model.ts";

const patterns = loadDenyPatterns();
test("deny list protects invariants and keeps allowed neighbors", () => {
  for (const model of [
    "openai/gpt-6-luna",
    "openai/gpt-6-luna-fast",
    "openai/gpt-6-luna-preview",
    "opencode-go-openai/gpt-6-luna",
    "opencode-go-openai-2/gpt-6-luna",
    "openrouter/recursive/flint-v1.0:free",
    "openrouter/recursive/flint-v1.0",
    "opencode/nemotron-3-ultra-free",
    "opencode/muse-spark-1.3-contributor-free",
    "opencode/ling-3.0-flash-fin-free",
    "opencode/mimo-v2.5-free",
    "openrouter/cohere/north-mini-code:free",
    "openrouter/poolside/laguna-xs-2.1:free",
    "openrouter/thinkingmachines/inkling:free",
    "openrouter/dots-studio/dots-3-note-preview:free",
    "openrouter/nex-agi/nex-n2.5-pro:free",
    "openrouter/liquid/lfm-2.5:free",
    "openrouter/inclusionai/ling-3.0-flash-sante:free",
  ])
    assert.equal(isDenied(model, patterns), true);
  for (const model of [
    "openai/gpt-5.6-luna",
    "opencode-go-openai/gpt-5.6-luna",
    "openrouter/recursive/flint-v1.01:free",
    "openrouter/recursive/flint-v1.0-preview:free",
    "openrouter/recursive/flint-v1.1:free",
    "openrouter/other/flint-v1.0:free",
    "opencode/big-pickle",
  ])
    assert.equal(isDenied(model, patterns), false);
});
test("preferred selection filters denied models and respects credentials", () => {
  assert.equal(
    selectModel({
      mode: "coordinator",
      available: ["openrouter/a-free", "opencode/big-pickle"],
      denyPatterns: patterns,
    }),
    "opencode/big-pickle",
  );
  assert.equal(
    selectModel({
      mode: "coordinator",
      available: ["openrouter/a-free"],
      denyPatterns: patterns,
      credentials: { openrouter: true },
    }),
    "openrouter/a-free",
  );
  assert.throws(() =>
    selectModel({
      mode: "refiner",
      available: ["openai/gpt-6-luna"],
      denyPatterns: patterns,
    }),
  );
});
test("provider credentials and preferred ordering control selection", () => {
  const available = [
    "openrouter/a-free",
    "openai/gpt-5.6-luna",
    "opencode-go-openai/qwen3.8-flash",
    "opencode/big-pickle",
  ];
  assert.equal(
    selectModel({
      mode: "coordinator",
      available,
      denyPatterns: patterns,
      credentials: { go: true, openrouter: true, openai: true },
    }),
    "opencode/big-pickle",
  );
  assert.equal(
    selectModel({
      mode: "refiner",
      available,
      denyPatterns: patterns,
      credentials: { go: true, openrouter: true, openai: true },
    }),
    "opencode-go-openai/qwen3.8-flash",
  );
  assert.throws(() =>
    selectModel({
      mode: "coordinator",
      available: ["openrouter/a-free"],
      denyPatterns: patterns,
    }),
  );
});
test("explicit request fails closed and resolution handles aliases and ambiguity", () => {
  assert.throws(() =>
    selectModel({
      mode: "coordinator",
      available: ["openai/gpt-6-luna"],
      denyPatterns: patterns,
      requested: "openai/gpt-6-luna",
      explicit: true,
    }),
  );
  assert.deepEqual(
    resolveModel("qwen-3.8-flash", ["opencode-go-openai/qwen3.8-flash"]),
    { status: "available", model: "opencode-go-openai/qwen3.8-flash" },
  );
  assert.equal(
    resolveModel("gpt", ["openai/gpt", "opencode/gpt"]).status,
    "ambiguous",
  );
  assert.deepEqual(resolveModel("GPT_5.6 Luna", ["openai/gpt-5.6-luna"]), {
    status: "available",
    model: "openai/gpt-5.6-luna",
  });
  assert.equal(resolveModel("missing", ["openai/gpt"]).status, "unavailable");
});
test("deny list rejects empty, blank, and invalid files", () => {
  const dir = mkdtempSync(join(tmpdir(), "deny-list-"));
  try {
    for (const text of [
      "",
      "\n",
      "[",
      "# comment | unsafe",
      "# comments only",
    ]) {
      const path = join(dir, "deny.txt");
      writeFileSync(path, text);
      assert.throws(() => loadDenyPatterns(path));
    }
    assert.throws(() => loadDenyPatterns(join(dir, "missing.txt")));
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test("CLI writes a chosen model and leaves output unchanged on failure", async () => {
  const { spawnSync } = await import("node:child_process");
  const dir = mkdtempSync(join(tmpdir(), "select-model-cli-"));
  try {
    const output = join(dir, "github-output");
    writeFileSync(output, "existing=value\n");
    const env = {
      ...process.env,
      SELECT_MODEL_MODE: "coordinator",
      AVAILABLE_MODELS: "opencode/big-pickle\nopenai/gpt-6-luna",
      GITHUB_OUTPUT: output,
    };
    const success = spawnSync(process.execPath, ["src/cli/select-model.ts"], {
      cwd: process.cwd(),
      env,
      encoding: "utf8",
    });
    assert.equal(success.status, 0, success.stderr);
    assert.match(
      await import("node:fs").then(({ readFileSync }) =>
        readFileSync(output, "utf8"),
      ),
      /model=opencode\/big-pickle/,
    );
    const prior = await import("node:fs").then(({ readFileSync }) =>
      readFileSync(output, "utf8"),
    );
    const failure = spawnSync(process.execPath, ["src/cli/select-model.ts"], {
      cwd: process.cwd(),
      env: {
        ...env,
        AVAILABLE_MODELS: "openai/gpt-6-luna",
        REQUESTED_MODEL: "openai/gpt-6-luna",
        IS_EXPLICIT_REQUEST: "true",
      },
      encoding: "utf8",
    });
    assert.notEqual(failure.status, 0);
    assert.equal(
      await import("node:fs").then(({ readFileSync }) =>
        readFileSync(output, "utf8"),
      ),
      prior,
    );
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});
