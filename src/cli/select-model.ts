import { appendFileSync } from "node:fs";
import {
  loadDenyPatterns,
  selectModel,
  type ModelMode,
} from "../workflows/select-model.ts";

try {
  const output = process.env.GITHUB_OUTPUT;
  if (!output) throw new Error("GITHUB_OUTPUT is required");
  const mode = process.env.SELECT_MODEL_MODE;
  if (mode !== "coordinator" && mode !== "refiner")
    throw new Error("SELECT_MODEL_MODE must be coordinator or refiner");
  const model = selectModel({
    mode: mode as ModelMode,
    available: (process.env.AVAILABLE_MODELS ?? "")
      .split(/\r?\n/)
      .filter(Boolean),
    denyPatterns: loadDenyPatterns(process.env.MODEL_DENY_LIST_PATH),
    requested: mode === "coordinator" ? process.env.REQUESTED_MODEL : undefined,
    explicit: process.env.IS_EXPLICIT_REQUEST === "true",
    credentials: {
      go: !!process.env.OPENCODE_GO_API_KEY,
      go2: !!process.env.OPENCODE_GO_2_API_KEY,
      openrouter: !!process.env.OPENROUTER_API_KEY,
      openai:
        !!process.env.OPENAI_PROXY_URL && !!process.env.OPENAI_PROXY_CALLER_KEY,
    },
  });
  appendFileSync(output, `model=${model}\n`);
  process.stdout.write(`Selected ${model}\n`);
} catch (error) {
  process.stderr.write(
    `${error instanceof Error ? error.message : String(error)}\n`,
  );
  process.exitCode = 1;
}
