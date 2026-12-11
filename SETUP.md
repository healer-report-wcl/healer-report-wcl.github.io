# Hosting the healer reports with uploads!

How it fits together:

1. Someone pastes a Warcraft Logs link into the box on the list page.
2. If that log is already on the site, they go straight to it.
3. Otherwise `/api/build` (the Netlify function in `netlify/functions/report.mjs`) starts the
   **Build report** workflow on GitHub (`.github/workflows/build-report.yml`) and sends them to
   `building.html`, which opens the report when it's ready.
4. The workflow runs `renew_report.py` for that log, commits `site/<code>/` and the updated list
   of logs, and pushes. Netlify sees the push and publishes the site (about a minute).

A log that is already building isn't started twice, and at most 3 builds run at once.

## One-time setup

### 1. Put the project on GitHub

Easiest with **GitHub Desktop** (https://desktop.github.com):

1. File > Add local repository > choose this folder. When it says it isn't a repository, click
   **create a repository**, keep the name (or pick one, such as `healer-reports`), and create it.
2. Check the file list: there must be no `.pdf`, `site_upload.zip` or anything with a key in it
   (`.gitignore` already leaves those out).
3. **Publish repository**. Public is fine (the logs are public on Warcraft Logs and the key stays
   in GitHub's secrets) and gives unlimited build minutes; a private one gets 2,000 minutes a month.

### 2. Add the Warcraft Logs key to GitHub

Repository > Settings > Secrets and variables > Actions > **New repository secret**:

- Name: `WCL_API_KEY`
- Value: your Warcraft Logs v1 client key

### 3. Make a GitHub token for Netlify

GitHub > your picture > Settings > Developer settings > Personal access tokens >
**Fine-grained tokens** > Generate new token:

- Repository access: **Only select repositories** > this repository
- Permissions > Repository permissions > **Actions: Read and write** (Metadata: read is added for you)
- Expiration: up to a year; set a reminder to renew it

Copy the token: GitHub shows it once.

### 4. Connect Netlify to the repository

In the Netlify site (timely-sherbet-a381be):

1. Site configuration > Build & deploy > Continuous deployment > **Link repository** > GitHub >
   pick the repository. Branch `main`. Leave the build command and publish directory as they are:
   `netlify.toml` sets them (publish `site`, functions `netlify/functions`).
2. Site configuration > Environment variables > add:
   - `GH_TOKEN`: the token from step 3
   - `GH_REPO`: `yourname/healer-reports` (owner/name of the repository)
3. Deploys > **Trigger deploy** > Deploy site, so the function picks up the variables.

From then on, don't drag files into Netlify any more: everything comes from GitHub.

### 5. Try it

Paste a Warcraft Logs link that isn't on the list yet into the box on the site. The building page
should show a clock, and the run should appear under the repository's **Actions** tab. When it
finishes, the report opens by itself.

## Day to day

- **Build a log by hand**: Actions > Build report > Run workflow > paste the report code.
  Tick **force** to rebuild a log that's already on the site (after changing the code, say).
- **Change the code or templates**: edit, commit and push as usual. Existing pages keep the old
  version until they're rebuilt with **force**.
- **Remove a log**: delete its `site/<code>/` folder, run `python renew_report.py --list`, commit, push.
- **A build failed**: open the run in the Actions tab for the error. Usual causes: the log is
  private, it isn't Classic Era, or Warcraft Logs dropped the connection (just try again).
- **Raid times** on the pages use US Central time (`TZ` in the workflow). Change it there if needed.
