---
name: vercel
description: >-
  Deploys to Vercel and operates projects with the Vercel CLI: preview, production and prebuilt deployments,
  CI with VERCEL_TOKEN, environment variables, domains and DNS checks, runtime and request logs, rollback and
  promotion, vercel.json (redirects, rewrites, cron jobs, clean URLs), and the file-upload deployment endpoints
  of the REST API. Use when a task deploys a project to Vercel, scripts the Vercel CLI, writes or fixes a
  vercel.json, adds, pulls or removes Vercel environment variables, adds, renews, moves or removes a domain, reads Vercel
  logs, rolls back a bad release, or debugs a deployment that fails or reads the wrong values.
license: Apache-2.0
compatibility: node >= 22
metadata:
  author: SharpSkills
  version: 1.0.1
  category: Development
  tags: vercel, deployment, cli, environment-variables, ci-cd
  sources: https://vercel.com/docs/cli.md https://vercel.com/docs/cli/deploy.md https://vercel.com/docs/cli/env.md
    https://vercel.com/docs/deployments/overview.md https://vercel.com/docs/environment-variables.md https://vercel.com/docs/limits.md
    https://vercel.com/docs/errors.md https://vercel.com/docs/cli/logs.md
    https://vercel.com/docs/cli/rollback.md https://vercel.com/docs/cli/promote.md https://vercel.com/docs/cli/domains.md
    https://vercel.com/docs/instant-rollback.md https://vercel.com/docs/cron-jobs.md
    https://vercel.com/docs/cron-jobs/manage-cron-jobs.md https://vercel.com/docs/project-configuration/vercel-json.md https://www.npmjs.com/package/vercel https://github.com/vercel/vercel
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

The helper below is named `vercel-cli.ts` on purpose. Do not call it `vercel.ts` (or `vercel.js`, `.mjs`, `.cjs`, `.mts`) in the project root: those names are Vercel's own [configuration file](https://vercel.com/docs/project-configuration/vercel-ts), and Vercel says to use only one configuration file. A helper with such a name next to a `vercel.json` is taken for a second one: in our check with CLI 69.12.0, `vercel build` stopped with `CONFLICTING_CONFIG_FILES`.

```typescript
// vercel-cli.ts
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
import { vercel } from "./vercel-cli.js";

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
import { vercel } from "./vercel-cli.js";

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
import { vercel } from "./vercel-cli.js";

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
import { vercel } from "./vercel-cli.js";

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

## Logs

This is the syntax of CLI 64.0.0 and later. `vercel logs` reads runtime logs; `vercel logs requests` reads CDN request records, which carry the HTTP status.

```bash
# Runtime errors in production, as JSON Lines
vercel logs runtime --environment production --query 'level:error' --since 50m --limit 1000 --json > errors.jsonl
jq -r 'select(.type == "summary") | .recordsReturned' errors.jsonl    # how many
jq -c 'select(.type == "log") | .data' errors.jsonl                    # the records

# Requests that answered 5xx
vercel logs requests --environment production --query 'httpStatus >= 500' --since 50m --json
```

- The defaults are the last 30 minutes and 100 records, all environments. The maximum `--limit` is 10,000.
- **`--since` beyond the plan's log retention is an error, not a shorter result**: the command exits with code 2 and returns no records. On Hobby even `--since 1h` fails for runtime logs, while `50m` works. Save the logs before they expire, and do not let a failed log export stop a rollback.
- **`--json` ends with a summary line**, even when nothing matched. Counting lines gives one too many; read `recordsReturned`. The fields of a record are under `.data`, not at the top level. `--non-interactive` implies `--json`.
- If `pagination.hasMore` in the summary is true, continue with `vercel logs --next <cursor>`. Do not repeat the filters: they are kept in the cursor, and passing them is a usage error.
- Old options: `--search`, `--source`, `--branch`, `--expand` and `-j` fail with a usage error. `--level`, `--status-code` and `--request-id` still run from v65.12.0 on, converted to their replacement with a warning; `--level` together with `--status-code` fails. Write `--query` (and `--json`) instead. `--follow` no longer streams.
- Build errors are not here: use `vercel inspect <url> --logs`.

## Rollback and Promotion

```bash
vercel rollback "$OLD_URL" --timeout 10m    # waits 3m by default; the rollback continues after a timeout
vercel rollback status
vercel promote "$FIXED_URL"                 # ends the rolled-back state
```

- **After a rollback, pushes to the production branch no longer go live.** Vercel turns off auto-assignment of production domains until you run `vercel promote`. `vercel alias set` or a new `--prod` build is not the documented way out, so tell the user what is pending.
- A rollback restores the old build with its old environment variables and cron definitions. Changed project settings do not apply.
- The target must have served production before. On Hobby it can only be the previous production deployment.
- One rollback at a time: a second is rejected while a rollback or promotion is in progress.
- `vercel promote` on a preview deployment makes a new production build, needs `--yes` in a script, and returns before that build ends. Wait with `vercel inspect <url> --wait`.

## Domains

```bash
vercel domains add shop.example.com my-project                  # attach to a project
vercel domains add shop.example.com my-project --force --confirm-name shop.example.com    # take it from another project
vercel domains verify shop.example.com --project my-project --json > dns.json
vercel domains remove old-example.com --confirm-name old-example.com
```

- **Moving and removing are approved by name.** Agents can't approve `domains remove` or `domains move` with `--yes`. Get a person's approval, then pass `--confirm-name <domain>`.
- `domains remove` takes the domain off the whole team, with its aliases and certificates. `domains move <domain> <team>` is for another team, not another project.
- `domains verify` compares DNS with the records that one project expects; without `--project` it uses the linked project. The exit code is non-zero when DNS is wrong, so under `set -e` a misconfigured domain stops the script: handle it if later steps must still run.
- `domains add <domain> <project> --redirect <other-domain> --redirect-status-code 308` makes a domain redirect. The default is 307.
- **`domains buy` and `domains renew` spend money.** Name the paying team with `--scope <team>`. Always pass `--json`: with it (and in CI, or without a terminal) the command does not prompt, and without `--amount` it charges nothing, prints the price as JSON (`.data.amount`, `.data.currency`) and **exits with a non-zero code by design**, so `set -e` or `|| exit` would throw the quote away: judge it by the JSON. In an interactive terminal without `--json` it asks instead, and a "yes" is a charge. After a person approves, run it once with `--amount <price> --json`; it refuses if the price has changed. A purchase also needs what the quote lists as missing: the registrant's `--first-name`, `--last-name` and `--phone`, the e-mail and address flags or `--use-billing-details`, and exactly one of `--auto-renew` and `--no-auto-renew`. A renewal needs none of these. `--no-wait` returns the order ID as soon as the order is accepted. After a failure check the order or `vercel domains inspect <domain>` before retrying, or the team can be charged twice.

## vercel.json

```json
{
  "$schema": "https://openapi.vercel.sh/vercel.json",
  "cleanUrls": true,
  "redirects": [
    { "source": "/blog/:path*", "destination": "/news/:path*" },
    { "source": "/old", "destination": "/new", "statusCode": 301 }
  ],
  "rewrites": [
    { "source": "/account", "missing": [{ "type": "cookie", "key": "auth_token" }], "destination": "/sign-in" }
  ],
  "functions": { "api/**/*.ts": { "maxDuration": 60 } },
  "crons": [
    { "path": "/api/digest", "schedule": "0 5 15 * *" },
    { "path": "/api/digest", "schedule": "30 5 * * 2" }
  ]
}
```

- **With `cleanUrls: true`, leave `.html` out of every `source` and `destination`** in `rewrites`: `/sign-in`, not `/sign-in.html`.
- A redirect is 308 by default and 307 with `"permanent": false`. For 301 or 302 use `statusCode`, and never together with `permanent`.
- Rewrites run after the filesystem: a `source` that matches an existing file has no effect. `has` and `missing` do not work in `vercel dev`.
- `api/*.ts` in `functions` matches one level only; `api/**/*.ts` matches all. `memory` cannot be set here with Fluid compute.
- **Cron** (a legacy feature: Vercel says Cron Jobs will be migrated to [Schedules](https://vercel.com/docs/schedules), which add time zones): the time zone is UTC, names such as `MON` are not supported, and day of month and day of week cannot both be set. For "the 15th and every Tuesday" write two entries with the same path.
- Cron jobs call the path with GET, on the production deployment only, and are not retried. Set `CRON_SECRET` and check `Authorization: Bearer <value>` in the handler. A redirecting path, for example because of `trailingSlash`, does not run the function.

## REST API Deployments

To deploy without the CLI, upload files by SHA-1 digest and create the deployment with `POST /v13/deployments`. Read `references/rest-deployments.md` before writing that code.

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
| `ROUTER_EXTERNAL_TARGET_ERROR` | Routing to an external target failed: a wrong route, an error answer from the target, or no reply within 120 seconds | Check the route, then that the external server is reachable, answers without error and within the limit, and that no firewall blocks the connection |
| Deployment rejected and not created | More than 15,000 source files uploaded | Deploy with `--archive=tgz` |
| Deployment fails on upload size | Source files exceed the plan's upload limit | Reduce the uploaded source files |
| Build interrupted and deployment fails | Build Step ran past the build time limit | Shorten the build, for example with Incremental Static Regeneration |
| Error on conflicting type flags | `--sensitive` or `--no-sensitive` contradicts `--type` | Pass only one type flag |
| `env pull --deployment` fails with `--project` | The deployment does not belong to that project | Correct the project or the deployment ID |
| `NEXT_PUBLIC_` variable is `undefined` in the browser | Values are inlined at build time, and dynamic lookups such as `process.env[name]` are not inlined | Reference the full name, set it for the environment you build, and redeploy |
| System variables are empty locally | Deployment-specific ones are set only when Vercel builds | Set the needed values in `.env.local` |

## Not Covered Here

- Writing Vercel Functions, Middleware and Build Output API output
- `routes`, `headers` and bulk redirects in `vercel.json`
- Other CLI commands, such as `blob`, `dns`, `certs`, `cache`, `connect` and `billing`
- Rolling Releases configuration and deployment policies
- Next.js framework behaviour and the Vercel Python SDK

For these, rely on general knowledge and the official documentation.
