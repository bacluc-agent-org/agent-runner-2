import { readFileSync } from "node:fs";
import { join } from "node:path";

export type ModelMode = "coordinator" | "refiner";
export interface SelectOptions {
  mode: ModelMode;
  available: string[];
  denyPatterns: RegExp[];
  requested?: string;
  explicit?: boolean;
  credentials?: {
    go?: boolean;
    go2?: boolean;
    openrouter?: boolean;
    openai?: boolean;
  };
}

export function loadDenyPatterns(
  path = join(process.cwd(), "scripts/model-deny-list.txt"),
): RegExp[] {
  const lines = readFileSync(path, "utf8")
    .replace(/\r?\n$/, "")
    .split(/\r?\n/);
  if (!lines.length || lines.some((line) => !line.trim()))
    throw new Error(`Invalid or empty model deny-list: ${path}`);
  const patterns = lines
    .map((line) => {
      if (line.trimStart().startsWith("#")) {
        if (line.includes("|"))
          throw new Error(`Invalid pipe in deny-list comment: ${path}`);
        return null;
      }
      try {
        return new RegExp(line);
      } catch {
        throw new Error(`Invalid model deny-list pattern: ${line}`);
      }
    })
    .filter((pattern): pattern is RegExp => pattern !== null);
  if (!patterns.length)
    throw new Error(`Model deny-list has no patterns: ${path}`);
  return patterns;
}

export function isDenied(model: string, patterns: RegExp[]): boolean {
  return patterns.some((pattern) => {
    pattern.lastIndex = 0;
    return pattern.test(model);
  });
}

export function resolveModel(
  requested: string,
  available: string[],
): { status: "available" | "ambiguous" | "unavailable"; model?: string } {
  if (available.includes(requested))
    return { status: "available", model: requested };
  if (!requested.includes("/")) {
    const alias =
      requested === "qwen-3.8-flash"
        ? "opencode-go-openai/qwen3.8-flash"
        : undefined;
    if (alias && available.includes(alias))
      return { status: "available", model: alias };
    const normalize = (value: string) =>
      value.toLowerCase().replace(/[^a-z0-9]/g, "");
    const found = available.filter(
      (model) => normalize(model.split("/").at(-1)!) === normalize(requested),
    );
    if (found.length === 1) return { status: "available", model: found[0] };
    if (found.length > 1) return { status: "ambiguous" };
  }
  return { status: "unavailable" };
}

export function selectModel(options: SelectOptions): string {
  const { available, denyPatterns, mode, credentials = {} } = options;
  const verified = available.filter((model) => !isDenied(model, denyPatterns));
  const requested = options.requested?.trim();
  if (requested) {
    const resolved = resolveModel(requested, available);
    if (
      options.explicit &&
      (resolved.status !== "available" ||
        isDenied(resolved.model ?? requested, denyPatterns))
    )
      throw new Error(
        `Explicit model request is denied or unavailable: ${requested}`,
      );
    if (
      resolved.status === "available" &&
      !isDenied(resolved.model!, denyPatterns)
    )
      return resolved.model!;
  }
  const eligible = (model: string) => {
    if (model === "opencode-go-openai/qwen3.8-flash") return !!credentials.go;
    if (model === "opencode-go-openai-2/qwen3.8-flash")
      return !!credentials.go2;
    if (model.startsWith("openrouter/")) return !!credentials.openrouter;
    if (model.startsWith("openai/")) return !!credentials.openai;
    return true;
  };
  const preferred =
    mode === "coordinator"
      ? [
          "opencode/big-pickle",
          "opencode-go-openai/qwen3.8-flash",
          "opencode-go-openai-2/qwen3.8-flash",
        ]
      : [
          "opencode-go-openai/qwen3.8-flash",
          "opencode-go-openai-2/qwen3.8-flash",
          "opencode/big-pickle",
        ];
  const candidates = [
    ...preferred,
    ...available.filter((model) => model.startsWith("openai/")),
    ...available.filter(
      (model) =>
        /^(opencode|openrouter)\//.test(model) && /(-free|:free)$/.test(model),
    ),
    ...verified,
  ];
  const selected = [...new Set(candidates)].find(
    (model) => verified.includes(model) && eligible(model),
  );
  if (!selected) throw new Error(`No ${mode} model is available`);
  return selected;
}
