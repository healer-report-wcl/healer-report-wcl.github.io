# Hosting the healer reports with uploads

How it fits together:

1. The site is on **GitHub Pages** (https://healer-report-wcl.github.io), published from the `site/` folder.
2. Someone pastes a Warcraft Logs link into the box on the list page. If that log is already on
   the site, they go straight to it.
3. Otherwise the page calls the upload function on **Netlify**
   (`timely-sherbet-a381be.netlify.app/api/build`, code in `netlify/functions/report.mjs`). It
   starts the **Build report** workflow on GitHub and sends them to `building.html`, which opens
   the report when it's ready.
4. The workflow runs `renew_report.py` for that log, commits `site/<code>/` and the updated list
   of logs, then publishes the site on GitHub Pages (`.github/workflows/pages.yml`).

A log that is already building isn't started twice, and at most 3 builds run at once.

Netlify only hosts the function and forwards old `netlify.app` links to GitHub Pages. Each
Netlify deploy costs credits, so `netlify.toml` skips deploys unless something under `netlify/`
or `netlify.toml` itself changed. New reports cost no Netlify credits.

## Settings

GitHub repository `healer-report-wcl/healer-report-wcl.github.io`:

- Settings > Pages > Source: **GitHub Actions**
- Settings > Secrets and variables > Actions: secret **`WCL_API_KEY`** (Warcraft Logs v1 client key)

Netlify site timely-sherbet-a381be (Manage > Keys and secrets):

- **`GH_TOKEN`**: fine-grained GitHub token, only this repository, permission **Actions: Read and write**.
  Renew it before it expires (GitHub > Settings > Developer settings > Fine-grained tokens).
- **`GH_REPO`**: `healer-report-wcl/healer-report-wcl.github.io`
- Optional `SITE_URL`: only if the site moves to its own domain (such as https://reports.example.com).

After changing a Netlify variable, the function needs a deploy to see it: commit any change
under `netlify/` (this costs 15 credits).

## Day to day

- **Build a log by hand**: Actions > Build report > Run workflow > paste the report code.
  Tick **force** to rebuild a log that's already on the site (after changing the code, say).
- **Change the code or templates**: edit, commit and push. The site republishes by itself;
  existing reports keep the old version until they're rebuilt with **force**.
- **Remove a log**: delete its `site/<code>/` folder, commit, push (the list is rebuilt on publish).
- **A build failed**: open the run in the Actions tab for the error. Usual causes: the log is
  private, it isn't Classic Era, or Warcraft Logs dropped the connection (just try again).
- **Raid times** on the pages use US Central time (`TZ` in build-report.yml).
