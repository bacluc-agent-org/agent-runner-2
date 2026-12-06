import { createServer } from "node:http";
import { Readable } from "node:stream";

const upstream = process.env.OPENAI_OAUTH_UPSTREAM ?? "https://chatgpt.com";
const tokenUrl =
  process.env.OPENAI_OAUTH_TOKEN_URL ?? "https://auth.openai.com/oauth/token";
const clientId =
  process.env.OPENAI_OAUTH_CLIENT_ID ?? "app_EMoB5dYj5s1M3k5G7J6Q";
const callerKey =
  process.env.OPENAI_PROXY_CALLER_KEY ??
  process.env.OPENAI_OAUTH_CALLER_KEY ??
  "";
const refreshSkew = Number(process.env.OPENAI_OAUTH_REFRESH_SKEW_MS ?? 300000);
const accessToken = { value: process.env.OPENAI_ACCESS_TOKEN ?? "" };
const refreshToken = { value: process.env.OPENAI_REFRESH_TOKEN ?? "" };
let refreshFlight: Promise<void> | undefined;
let expiresAt = Number(process.env.OPENAI_ACCESS_TOKEN_EXPIRES_AT ?? 0);

function accountId(value: string): string {
  try {
    const payload = JSON.parse(
      Buffer.from(value.split(".")[1], "base64url").toString(),
    );
    const id = payload["https://api.openai.com/auth"]?.chatgpt_account_id;
    if (typeof id !== "string" || !id) throw new Error();
    return id;
  } catch {
    throw new Error("OAuth token has no ChatGPT account id");
  }
}

function tokenExpiry(value: string): number {
  if (expiresAt > 0) return expiresAt;
  try {
    const exp = JSON.parse(
      Buffer.from(value.split(".")[1], "base64url").toString(),
    ).exp;
    return typeof exp === "number" ? exp * 1000 : Number.POSITIVE_INFINITY;
  } catch {
    return Number.POSITIVE_INFINITY;
  }
}

async function refresh(): Promise<void> {
  if (!refreshToken.value)
    throw new Error("OAuth credential has no refresh token");
  const response = await fetch(tokenUrl, {
    method: "POST",
    headers: {
      "Content-Type": "application/x-www-form-urlencoded",
      "User-Agent": "opencode/1.18.32",
    },
    body: new URLSearchParams({
      grant_type: "refresh_token",
      refresh_token: refreshToken.value,
      client_id: clientId,
      scope: "openid profile email offline_access",
    }),
  });
  if (!response.ok)
    throw new Error(`OAuth refresh failed with HTTP ${response.status}`);
  const result = (await response.json()) as {
    access_token?: string;
    refresh_token?: string;
    expires_in?: number;
  };
  if (!result.access_token)
    throw new Error("OAuth refresh returned no access token");
  accessToken.value = result.access_token;
  if (result.refresh_token) refreshToken.value = result.refresh_token;
  expiresAt = Date.now() + (Number(result.expires_in) || 3600) * 1000;
}

async function validAccessToken(): Promise<string> {
  if (Date.now() + refreshSkew >= tokenExpiry(accessToken.value)) {
    refreshFlight ??= refresh().finally(() => {
      refreshFlight = undefined;
    });
    await refreshFlight;
  }
  if (!accessToken.value)
    throw new Error("OAuth credential has no access token");
  return accessToken.value;
}

function targetPath(path: string): string {
  if (path === "/v1/models")
    return "/backend-api/codex/models?client_version=1.18.32";
  if (path.startsWith("/v1/")) return `/backend-api/codex/${path.slice(4)}`;
  return path;
}

const server = createServer(async (request, response) => {
  try {
    if (request.headers.authorization !== `Bearer ${callerKey}` || !callerKey) {
      response.writeHead(401, { "Content-Type": "application/json" });
      response.end('{"error":"unauthorized"}');
      return;
    }
    const token = await validAccessToken();
    const body =
      request.method === "GET" || request.method === "HEAD"
        ? undefined
        : await readBody(request);
    const target = new URL(targetPath(request.url ?? "/"), upstream);
    const headers = new Headers();
    for (const [name, value] of Object.entries(request.headers)) {
      if (
        value &&
        !["authorization", "host", "content-length", "connection"].includes(
          name,
        )
      )
        headers.set(name, Array.isArray(value) ? value.join(", ") : value);
    }
    headers.set("Authorization", `Bearer ${token}`);
    headers.set("ChatGPT-Account-Id", accountId(token));
    headers.set("Originator", "opencode");
    headers.set("User-Agent", "opencode/1.18.32");
    headers.set("x-codex-beta-features", "remote_compaction_v2");
    headers.set(
      "session-id",
      `${process.env.GITHUB_RUN_ID ?? "local"}-${process.env.GITHUB_RUN_ATTEMPT ?? "1"}`,
    );
    const upstreamResponse = await fetch(target, {
      method: request.method,
      headers,
      body,
    });
    response.writeHead(
      upstreamResponse.status,
      Object.fromEntries(upstreamResponse.headers),
    );
    if (upstreamResponse.body)
      Readable.fromWeb(upstreamResponse.body as never).pipe(response);
    else response.end();
  } catch (error) {
    response.writeHead(502, { "Content-Type": "application/json" });
    response.end(
      JSON.stringify({
        error: error instanceof Error ? error.message : "proxy request failed",
      }),
    );
  }
});

function readBody(
  request: import("node:http").IncomingMessage,
): Promise<Buffer> {
  return new Promise((resolve, reject) => {
    const chunks: Buffer[] = [];
    request.on("data", (chunk) => chunks.push(Buffer.from(chunk)));
    request.on("end", () => resolve(Buffer.concat(chunks)));
    request.on("error", reject);
  });
}

server.listen(0, "127.0.0.1", () => {
  const address = server.address();
  if (address && typeof address !== "string")
    process.stdout.write(`http://127.0.0.1:${address.port}\n`);
});

for (const signal of ["SIGINT", "SIGTERM"] as const)
  process.once(signal, () => server.close(() => process.exit(0)));
