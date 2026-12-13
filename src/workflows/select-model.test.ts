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
    "opencode-go-openai/gpt-6-luna",
    "openrouter/recursive/flint-v1.0:free",
  ])
    assert.equal(isDenied(model, patterns), true);
  for (const model of [
    "openai/gpt-5.6-luna",
    "openrouter/recursive/flint-v1.01:free",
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
});
test("deny list rejects empty, blank, and invalid files", () => {
  const dir = mkdtempSync(join(tmpdir(), "deny-list-"));
  try {
    for (const text of ["", "\n", "["]) {
      const path = join(dir, "deny.txt");
      writeFileSync(path, text);
      assert.throws(() => loadDenyPatterns(path));
    }
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});
