# REST API Deployments

Upload each file's bytes, then reference them by SHA-1 digest:

```typescript
import { createHash } from "node:crypto";
import { readFile } from "node:fs/promises";

const { VERCEL_TOKEN, VERCEL_TEAM_ID } = process.env;
if (!VERCEL_TOKEN || !VERCEL_TEAM_ID) {
  throw new Error("VERCEL_TOKEN and VERCEL_TEAM_ID are required");
}

async function post(path: string, headers: Record<string, string>, body: BodyInit): Promise<Response> {
  const url = `https://api.vercel.com${path}?teamId=${VERCEL_TEAM_ID}`;
  const res = await fetch(url, {
    method: "POST",
    headers: { Authorization: `Bearer ${VERCEL_TOKEN}`, ...headers },
    body,
  });
  if (!res.ok) throw new Error(`${path} returned ${res.status}: ${await res.text()}`);
  return res;
}

// Hash the exact bytes sent, including any trailing newline
const bytes = new Uint8Array(await readFile("index.html"));
const sha = createHash("sha1").update(bytes).digest("hex");

await post(
  "/v2/files",
  { "x-vercel-digest": sha, "Content-Type": "application/octet-stream" },
  bytes,
);

await post(
  "/v13/deployments",
  { "Content-Type": "application/json" },
  JSON.stringify({
    name: "my-static-site",
    files: [{ file: "index.html", sha, size: bytes.byteLength }],
  }),
);
```

For multiple files, upload each one and add one `files` entry per file, with `file` relative to the project root.

`readyState: "READY"` means only that the build is ready. A production deployment starts serving production traffic when `readySubstate` is `PROMOTED`; during a Rolling Release, `ROLLING` means it serves part of it. Listen for the `deployment.promoted` webhook instead of polling.
