// Report uploads for the healer site.
//
//   POST /api/build   {"url": "<Warcraft Logs link or report code>"}
//     ready     the report is already on the site      -> {status: "ready", href: "/<code>/"}
//     building  a build is running, or was just started -> {status: "building", href: "/building.html?code=<code>"}
//   GET  /api/status?code=<code>
//     {status: "ready" | "building" | "failed" | "unknown"}
//
// Builds run in GitHub Actions (.github/workflows/build-report.yml), which commits the pages
// and publishes them on GitHub Pages. The pages there call this function across sites, so
// every answer allows any origin. Settings (Netlify: Keys and secrets / environment variables):
//   GH_TOKEN   fine-grained GitHub token for this repository only, permission "Actions: Read and write"
//   GH_REPO    owner/name of the repository, such as yourname/yourname.github.io
//   GH_BRANCH  branch to build on (default main)
//   SITE_URL   where the pages are published (default: the repository's GitHub Pages address)

const CODE_RE = /^[A-Za-z0-9]{16}$/;
const WORKFLOW = "build-report.yml";
const MAX_ACTIVE = 3;              // builds running at once; more waits for a free slot
const ACTIVE = new Set(["queued", "in_progress", "waiting", "requested", "pending"]);
const DEPLOY_GRACE_MS = 10 * 60e3; // a finished build's pages should be live within this

export const config = { path: ["/api/build", "/api/status"] };

const CORS = {
  "access-control-allow-origin": "*",
  "access-control-allow-methods": "GET, POST, OPTIONS",
  "access-control-allow-headers": "content-type",
  "access-control-max-age": "86400",
};

const json = (body, status = 200) => new Response(JSON.stringify(body), {
  status, headers: { "content-type": "application/json", "cache-control": "no-store", ...CORS },
});

// The published site: SITE_URL, else GitHub Pages for GH_REPO
// (owner/owner.github.io -> https://owner.github.io, owner/name -> https://owner.github.io/name).
export function siteUrl(env = process.env) {
  if (env.SITE_URL) return env.SITE_URL.replace(/\/+$/, "");
  const [owner, name = ""] = String(env.GH_REPO || "").split("/");
  const host = `${owner.toLowerCase()}.github.io`;
  return name.toLowerCase() === host ? `https://${host}` : `https://${host}/${name}`;
}

// A report code from a link (vanilla.warcraftlogs.com/reports/<code>...) or a bare code.
export function codeFrom(input) {
  const s = String(input || "").trim();
  if (CODE_RE.test(s)) return { code: s };
  let u;
  try { u = new URL(/^https?:\/\//i.test(s) ? s : "https://" + s); } catch { return { error: "That doesn't look like a Warcraft Logs link." }; }
  if (!/(^|\.)warcraftlogs\.com$/i.test(u.hostname)) return { error: "That doesn't look like a Warcraft Logs link." };
  if (u.hostname.toLowerCase() !== "vanilla.warcraftlogs.com")
    return { error: "Only Classic Era logs are supported (links on vanilla.warcraftlogs.com)." };
  const m = u.pathname.match(/^\/reports\/([A-Za-z0-9]{16})(\/|$)/);
  return m ? { code: m[1] } : { error: "Couldn't find a report code in that link. It should look like vanilla.warcraftlogs.com/reports/AbC123..." };
}

async function gh(path, opts = {}) {
  return fetch(`https://api.github.com/repos/${process.env.GH_REPO}${path}`, {
    ...opts,
    headers: {
      authorization: `Bearer ${process.env.GH_TOKEN}`,
      accept: "application/vnd.github+json",
      "x-github-api-version": "2022-11-28",
      "user-agent": "healer-reports",
      ...(opts.body ? { "content-type": "application/json" } : {}),
    },
  });
}

// Is the report's page published? (The query string gets past GitHub Pages' cache of a 404.)
async function isLive(code) {
  try {
    const res = await fetch(`${siteUrl()}/${code}/index.html?t=${Date.now()}`, { method: "HEAD" });
    return res.ok;
  } catch { return false; }
}

async function recentRuns() {
  const res = await gh(`/actions/workflows/${WORKFLOW}/runs?per_page=100&event=workflow_dispatch`);
  if (!res.ok) throw new Error(`GitHub answered ${res.status}`);
  return (await res.json()).workflow_runs || [];
}

// This report's newest build: building, deploying (done, pages still going live) or failed.
// "cancelled" happens when a newer build's publish replaced this one's: its pages go out with it.
function buildState(runs, code) {
  const r = runs.find(x => x.display_title === `Build ${code}`);  // newest first
  if (!r) return null;
  if (ACTIVE.has(r.status)) return "building";
  if (r.conclusion === "success" || r.conclusion === "cancelled")
    return Date.now() - Date.parse(r.updated_at) < DEPLOY_GRACE_MS ? "building" : null;
  return Date.now() - Date.parse(r.updated_at) < DEPLOY_GRACE_MS ? "failed" : null;
}

export default async (req) => {
  const url = new URL(req.url);
  if (req.method === "OPTIONS") return new Response(null, { status: 204, headers: CORS });
  if (!process.env.GH_TOKEN || !process.env.GH_REPO)
    return json({ error: "Uploads aren't set up on this site yet (GH_TOKEN and GH_REPO are missing)." }, 500);

  if (url.pathname.endsWith("/status")) {
    const code = url.searchParams.get("code") || "";
    if (!CODE_RE.test(code)) return json({ error: "Bad report code." }, 400);
    if (await isLive(code)) return json({ status: "ready", href: `/${code}/` });
    try {
      return json({ status: buildState(await recentRuns(), code) || "unknown" });
    } catch (e) {
      return json({ status: "unknown", error: String(e.message || e) });
    }
  }

  if (req.method !== "POST") return json({ error: "Use POST." }, 405);
  const body = await req.json().catch(() => ({}));
  const { code, error } = codeFrom(body.url);
  if (!code) return json({ error }, 400);
  const building = { status: "building", code, href: `/building.html?code=${code}` };
  if (await isLive(code)) return json({ status: "ready", code, href: `/${code}/` });

  let runs;
  try { runs = await recentRuns(); } catch (e) {
    return json({ error: "Couldn't reach GitHub to start the build. Try again in a minute." }, 502);
  }
  if (buildState(runs, code) === "building") return json(building);  // already on its way
  if (runs.filter(r => ACTIVE.has(r.status)).length >= MAX_ACTIVE)
    return json({ error: "A few reports are building right now. Try again in a few minutes." }, 429);

  const res = await gh(`/actions/workflows/${WORKFLOW}/dispatches`, {
    method: "POST",
    body: JSON.stringify({ ref: process.env.GH_BRANCH || "main", inputs: { code } }),
  });
  if (res.status !== 204) return json({ error: `Couldn't start the build (GitHub answered ${res.status}).` }, 502);
  return json(building);
};
