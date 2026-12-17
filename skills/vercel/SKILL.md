---
name: vercel
description: 'Covers the Vercel CLI (npm package vercel) and the file-upload deployment endpoints of the
  Vercel REST API: preview and production deployments, prebuilt deployments, CI authentication with VERCEL_TOKEN,
  environment variables with Config and Secret types, deployment verification, and platform limits. Includes
  the stdout and exit-code behaviour needed to script the CLI safely. Trigger phrases: "deploy to Vercel",
  "vercel deploy --prod", "vercel env pull", "vercel env add", "preview deployment", "vercel deploy --prebuilt",
  "VERCEL_TOKEN in CI", "environment variable not updating on Vercel". Use when a task deploys a project
  to Vercel, scripts the Vercel CLI, manages Vercel environment variables, or debugs a Vercel deployment
  that fails or reads the wrong values.'
license: Apache-2.0
compatibility: node >= 22
metadata:
  author: SharpSkills
  version: 1.0.0
  category: Development
  tags: vercel, deployment, cli, environment-variables, ci-cd
  sources: https://vercel.com/docs/cli.md https://vercel.com/docs/cli/deploy.md https://vercel.com/docs/cli/env.md
    https://vercel.com/docs/deployments/overview.md https://vercel.com/docs/environment-variables.md https://vercel.com/docs/limits.md
    https://vercel.com/docs/errors.md https://www.npmjs.com/package/vercel https://github.com/vercel/vercel
    https://github.com/vercel/vercel/releases
---

# Vercel

Vercel is a platform for building and deploying web applications, driven from code through the `vercel` CLI or the REST API.

## Installation

```bash
npm install vercel
```

The npm package is the command-line interface and requires Node.js 22 or later. Run it as a process, as shown below.

For a machine-wide CLI on macOS or Linux, the recommended install is `curl -fsSL https://vercel.com/setup.sh | bash`, then open a new terminal.

**Authentication.** `vercel login` needs manual input. In CI, create a token on the account tokens page and set `VERCEL_TOKEN`. Prefer it to `--token`, which can be visible in process lists and logs. If both are set, `--token` wins.

## Deployments

**Check for a first deployment before deploying.** The first deployment of a project is always production: plain `vercel deploy` takes the project's production domains, and `--environment preview` is refused with exit code 1. Run `vercel list`: if there are no deployments and the site must not go live, run `vercel deploy --prod --skip-domain` first. Later deployments without `--prod` are previews.

`vercel` with no subcommand is `vercel deploy`. A non-zero exit code means failure, with details on stderr.

```typescript
// vercel.ts
import { spawn } from "node:child_process";

// Reads VERCEL_TOKEN from the inherited environment.
export function vercel(args: string[], input = ""): Promise<string> {
  return new Promise((resolve, reject) => {
    const child = spawn("npx", ["vercel", ...args]);
    let stdout = "";
    let stderr = "";
    child.stdout.on("data", (chunk: Buffer) => { stdout += chunk.toString(); });
    child.stderr.on("data", (chunk: Buffer) => { stderr += chunk.toString(); });
    child.on("error", reject);
    child.on("close", (code) => {
      if (code === 0) resolve(stdout.trim());
      else reject(new Error(`vercel exited with ${code}: ${stderr}`));
    });
    child.stdin.end(input);
  });
}
```

```typescript
import { vercel } from "./vercel.js";

// stdout is the URL in a plain shell, but a JSON document when the CLI detects an
// agent or runs non-interactively. The URL is then in `deployment.url`; with --json, in `url`.
export async function deploy(args: string[] = []): Promise<string> {
  const out = await vercel(["deploy", ...args]);
  if (!out.startsWith("{")) return out;
  const doc = JSON.parse(out) as { url?: string; deployment?: { url?: string } };
  const url = doc.deployment?.url ?? doc.url;
  if (!url) throw new Error(`No deployment URL in: ${out}`);
  return url;
}

// Compare with text that only the real page contains: see "Smoke tests" below.
export async function check(url: string, expected: string): Promise<void> {
  for (let attempt = 1; attempt <= 3; attempt++) {
    const body = await vercel(["curl", "/", "--deployment", url, "--", "--fail"]);
    if (body.includes(expected)) return;
    await new Promise((done) => setTimeout(done, 5000));
  }
  throw new Error(`${url} did not return the expected page`);
}

const preview = await deploy();
await check(preview, "Welcome to Acme");
console.log(preview);
```

**Smoke tests.** `vercel curl` gets through Deployment Protection, but its exit code proves little:

- It exits 0 on a 404. Add `-- --fail` to get a non-zero code.
- It can exit 0 with the page "Protected by Vercel Authentication" instead of the site, mostly on the first call for a project, and `--fail` does not catch that (the status is 302). Look for expected text in the body and retry.
- The first call adds a Protection Bypass for Automation secret to the project. It stays until it is revoked, so tell the user.

Check a deployment for errors with `vercel logs --deployment <deployment-id> --query 'level:error'`.

| Option | Behaviour |
| --- | --- |
| `--prod` | Deploys to the production domain |
| `--skip-domain` | Requires `--prod`; does not assign production domains. Finish later with `vercel promote` |
| `--yes` | Accepts project setup defaults; does not choose a team |
| `--scope` | Selects the team; pass it with `--yes` if you belong to more than one |
| `--project <name-or-id>` | Targets a project without linking the directory |
| `--cwd <path>` | Uses another project root |
| `--env KEY=value` | Sets a runtime variable; repeat per variable |
| `--build-env KEY=value` | Sets a build-step variable; repeat per variable |
| `--force` | Skips the build cache; add `--with-cache` to retain it |
| `--no-wait` | Exits before the deployment finishes |
| `--logs` | Also prints build logs |
| `--json` | Makes stdout a JSON document |
| `--archive=tgz` | Compresses files before upload; use for thousands of files |
| `--regions sfo1` | Sets the function regions |
| `--meta KEY=value` | Adds metadata, filterable with `vercel list --meta` |
| `--dry` | Previews the deployment without uploading |
| `--temporary` | Deploys without an account; prints a live URL and a claim URL |

### Git branch association

A checkout with a detached HEAD or no Git metadata can lose its branch association, and with it branch-specific Preview variables and domains. Pass the branch name explicitly, not a pull request merge ref:

```typescript
import { vercel } from "./vercel.js";

const branch = process.argv[2];
if (!branch) throw new Error("Pass the branch name as the first argument");

await vercel([
  "deploy",
  "--meta", "githubDeployment=1",
  "--meta", `githubCommitRef=${branch}`,
]);
```

For GitLab use `gitlabDeployment=1` and `gitlabCommitRef`. For Bitbucket use `bitbucketDeployment=1` and `bitbucketCommitRef`.

## Prebuilt Deployments

Build locally or in your own CI, then upload only `.vercel/output`:

```typescript
import { vercel } from "./vercel.js";

// Saves settings and variables under .vercel/, where `vercel build` reads them
await vercel(["pull", "--yes", "--environment=preview"]);
await vercel(["build"]);
console.log(await vercel(["deploy", "--prebuilt", "--archive=tgz"]));
```

- Use `vercel pull` before `vercel build`, not `vercel env pull`. It reads `development` by default: pass `--environment=production` or `--environment=preview` to match the build.
- **Name the same environment in all three commands.** `vercel build` defaults to `preview` whatever was pulled, so a staging release built without the flag silently gets Preview values, or none. For a custom environment: `vercel pull --yes --environment=staging`, `vercel build --environment=staging`, `vercel deploy --prebuilt --environment=staging`.
- **Stop if `vercel pull` fails.** When the environment does not exist in the project, `pull` exits 1, but `build` and `deploy --prebuilt` with the same name still exit 0 and publish a site without its variables.
- `vercel build --prod` makes a production build.
- **Secrets are not available to a local build.** `vercel pull` writes `API_KEY="[SENSITIVE]"`, the build succeeds, and that literal text ends up in the output. If the build step reads a Secret, deploy from source, or put the value into the pulled file from your CI's own secret store before `vercel build`.
- System Environment Variables are missing at build time with `--prebuilt`. If the framework needs them, deploy from source or Git.
- Next.js Skew Protection with `--prebuilt` requires a custom deployment ID, which cannot start with `dpl_`.

## Environment Variables

Each variable is **Config** (readable by authorized members) or **Secret** (write-only after saving).

```typescript
import { vercel } from "./vercel.js";

const apiKey = process.env.API_KEY;
if (!apiKey) throw new Error("API_KEY is required");

// Pass secrets through stdin, not --value
await vercel(
  ["env", "add", "API_KEY", "--environment", "production,preview", "--type", "secret"],
  apiKey,
);

// Piped input cannot answer the update confirmation, so --yes is needed
await vercel(
  ["env", "update", "API_KEY", "--environment", "preview", "--yes"],
  apiKey,
);

// Variables apply only to new deployments
await vercel(["deploy", "--prod"]);
```

| Target | Default type |
| --- | --- |
| Production | `secret` |
| Preview | `secret` |
| Custom environments | `secret` |
| Development | `config` |

Variables with a public framework prefix such as `NEXT_PUBLIC_` are stored as Config.

| Command | Purpose |
| --- | --- |
| `vercel env list --environment preview --git-branch <branch>` | List variables for a branch |
| `vercel env add <name> --environment production --force` | Overwrite without prompting |
| `vercel env remove <name> --environment production --confirm-name <name>` | Remove without a prompt |
| `vercel env pull [file]` | Write Development variables; the default file is `.env.local` |
| `vercel env pull --environment=preview --git-branch=<branch>` | Pull another environment or branch |
| `vercel env pull .env.deployment.local --deployment dpl_xxx` | Pull one deployment's build variables |
| `vercel env run -e preview -- npm test` | Run a command without writing variables to disk |

`vercel env run` defaults to `development`, and the `--` separator is required. It cannot supply Secrets: the variable is empty in the command, with only a warning on stderr. `vercel dev` loads Development variables into memory, so it needs no prior `env pull`.

## REST API Deployments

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

## Limits

Plan quotas (deployments per day, upload size, function duration, log retention) change: read the current values at https://vercel.com/docs/limits.

- A CLI deployment accepts at most 15,000 source files without `--archive=tgz`.
- Environment variables total 64 KB per deployment, names and values combined, with at most 1000 per environment per project.
- Functions and Middleware on the `edge` runtime are limited to 5 KB per variable.

## Gotchas

- **The first deployment of a project is always production**, even without `--prod`.
- **Deploy stdout changes shape.** It is the URL by default, but a JSON document with `--json`, with `--non-interactive`, or when the CLI detects an agent.
- **Variable changes do not reach existing deployments.** Redeploy to apply them.
- **`vercel env pull` can delete local-only keys.** If the team, project, environment, branch or deployment differs from the file's previous pull, local-only keys are removed. Use a separate file per context.
- **Pulled Secrets are placeholders.** If no local value exists, the CLI writes `[SENSITIVE]` for you to replace.
- **`.env` files can be uploaded with the source.** `.env.local` and `.env.*.local` are left out, but `.env` and names such as `.env.deployment` are not. Pull into a name that ends in `.local`, and check with `vercel deploy --dry`.
- **`vercel env update --environment X` is not limited to X.** The new value applies to every environment that the variable covers.
- **A Secret cannot be switched to Config.** Remove it and add it again with `--type config`.
- **Agents cannot approve `vercel env remove` with `--yes`.** The CLI exits with code 2 and prints `action_required`. Pass `--confirm-name` after a person approves. In a plain shell `--yes` still removes, with a deprecation warning.
- **`--environment` and `--git-branch` need CLI 64.6.0 or later** on `env add`, `list`, `remove` and `update`.
- **`vercel redeploy` on a prebuilt deployment does not rebuild.** It reuses the prebuilt output.
- **`--archive` can slow down later deployments** because it negates source file caching.
- **`--skip-domain` overrides** the Auto-assign Custom Production Domains project setting.
- **Single-file deployments ignore the linked project.** `vercel index.html` deploys to a project named after the file unless you pass `--project`.
- **`VERCEL_ENV` is `preview` in custom environments.** Read `VERCEL_TARGET_ENV` for the custom environment's name.
- **Turborepo can reuse a build made with other values** unless variables are listed in `env` or `globalEnv` in `turbo.json`.

## For Agents

- Check `vercel --version` first, then run `vercel doctor` if the version is unexpected. `doctor` needs no login or linked project.
- Deploy a preview, verify the page text with `vercel curl` and errors with `vercel logs`, then run `vercel deploy --prod`. For a project with no deployments, warn the user that the first one goes to production.
- Pass `--scope` together with `--yes` when the account has more than one team.
- If the CLI isn't logged in, use `vercel deploy --temporary` and give the user the claim URL, because unclaimed deployments expire. It does not work in CI or in a linked directory.
- Ask the user before removing a variable, then pass `--confirm-name`.
- Prefer `vercel env run -- <command>` to `vercel env pull` when Config values should not be written to disk.
- Look up undocumented flags with `vercel docs search "<query>"` and `vercel docs inspect <page>`. Both print without a login.

## Failure Modes

| Error | Cause | Fix |
| --- | --- | --- |
| `unsupported_install` | `vercel upgrade` cannot update the copy that your shell runs | Run `vercel doctor` to find other copies and correct the `PATH` order |
| `ROUTER_EXTERNAL_TARGET_ERROR` | An external rewrite or route target did not reply within 120 seconds | Make the external server respond within the limit |
| Deployment rejected and not created | More than 15,000 source files uploaded | Deploy with `--archive=tgz` |
| Deployment fails on upload size | Source files exceed the plan's upload limit | Reduce the uploaded source files |
| Build interrupted and deployment fails | Build Step ran past the build time limit | Shorten the build, for example with Incremental Static Regeneration |
| Error on conflicting type flags | `--sensitive` or `--no-sensitive` contradicts `--type` | Pass only one type flag |
| `env pull --deployment` fails with `--project` | The deployment does not belong to that project | Correct the project or the deployment ID |
| `NEXT_PUBLIC_` variable is `undefined` in the browser | Values are inlined at build time, and dynamic lookups such as `process.env[name]` are not inlined | Reference the full name, set it for the environment you build, and redeploy |
| System variables are empty locally | Deployment-specific ones are set only when Vercel builds | Set the needed values in `.env.local` |

## Not Covered Here

- `vercel.json` project configuration, including rewrites, redirects, headers and cron syntax
- Writing Vercel Functions, Middleware and Build Output API output
- Other CLI commands, such as `blob`, `dns`, `certs`, `domains`, `cache`, `connect` and `billing`
- Rollbacks, Rolling Releases configuration and deployment policies
- Next.js framework behaviour and the Vercel Python SDK

For these, rely on general knowledge and the official documentation.
