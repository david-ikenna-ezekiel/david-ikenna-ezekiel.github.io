# Automations And Runbooks

This file tracks every automation-like behavior used by the site.

## 1) Build-time automation

### Essay page generation

- Name: `generate-essays`
- Trigger: Manual run when `content/essay-metadata.csv` changes for `generated` essays
- Source: `scripts/generate-essays.sh`
- Command:
  ```bash
  ./scripts/generate-essays.sh
  ```
- Inputs: `content/essay-metadata.csv`
- Outputs: `essays/*.html`
- Notes:
  - Only rows marked `generated` are rendered by this script.
  - Hand-written essays remain manual and are not overwritten.
- Rollback:
  - Restore prior `essays/*.html` files from version control.

### New essay scaffold + metadata entry

- Name: `new-essay`
- Trigger: Manual run when starting a new essay
- Source: `scripts/new-essay.sh`
- Command:
  ```bash
  ./scripts/new-essay.sh <section> <slug> "<title>" "<lede>"
  ```
- Inputs:
  - `content/essay-metadata.csv`
  - section: `life`, `data`, or `business`
- Outputs:
  - appends a metadata row with today's ISO date as `publish_date`
  - creates `essays/<slug>.html`
  - refreshes archive pages
- Notes:
  - `publish_date` auto-fills with the current date and can be edited later in metadata.

### Metadata sync

- Name: `sync-essay-metadata`
- Trigger: Manual run after editing titles or publish dates in metadata
- Source: `scripts/sync-essay-metadata.sh`
- Command:
  ```bash
  ./scripts/sync-essay-metadata.sh
  ```
- Inputs: `content/essay-metadata.csv`
- Outputs:
  - updates article titles, meta descriptions, and displayed publish dates in `essays/*.html`

### Archive rendering

- Name: `render-essay-archives`
- Trigger: Manual run after editing metadata
- Source: `scripts/render-essay-archives.sh`
- Command:
  ```bash
  ./scripts/render-essay-archives.sh
  ```
- Inputs: `content/essay-metadata.csv`
- Outputs:
  - `essays-life.html`
  - `essays-data.html`
  - `essays-business.html`

### YouTube catalogue refresh

- Name: `update-youtube-catalogue`
- Trigger: Manual run when you want to refresh the catalogue locally
- Source:
  - `scripts/import-youtube-catalogue.py`
  - `scripts/youtube_data_api.py` (optional official public-data route)
  - `scripts/render-youtube-catalogue.py`
  - `scripts/update-youtube-catalogue.sh`
- Command:
  ```bash
  ./scripts/update-youtube-catalogue.sh
  ```
- Inputs:
  - YouTube channel videos page: `https://www.youtube.com/@thedatasignal/videos`
  - fallback source: `youtube-cv-timeline.html` when `yt-dlp` is unavailable locally
- Outputs:
  - `content/youtube-catalogue.json`
  - `youtube-cv-timeline.html`
- Notes:
  - Local runs allow HTML fallback so the page can still be regenerated without network access.
  - CI runs use `--no-fallback`; the live-page fallback must parse at least one actual live record before merging cached records. A zero-result fetch fails without changing the catalogue or advancing its timestamp.
  - Identical records do not advance the timestamp or trigger a refresh commit.
  - Recommended: enable the [YouTube Data API v3](https://developers.google.com/youtube/data/guides/authentication) in a Google Cloud project, create an API key restricted to that API, and add it as the repository Actions secret `YOUTUBE_API_KEY` (never commit the key or share it in chat). No channel OAuth, login cookie, or write access is needed.
  - Setting the secret opts into the official uploads playlist: this includes public Shorts and completed live uploads as well as ordinary videos, unlike the original videos-tab scrape. Review that scope before setting the key. The API route pages through all uploads, retrieves public video details in batches, excludes non-public and upcoming/live items, and fails closed if the API request fails. It does not fall back to cached data.
  - Until the secret is set, CI reads the public Videos tab directly (without installing or retrying yt-dlp). If YouTube blocks or changes that page, the run fails rather than reporting a fake refresh. Local manual runs still support yt-dlp and the explicitly allowed local fallback.
  - Run tests with `python -m unittest discover -s tests -p 'test_youtube_catalogue.py'`. Run the workflow manually on a repair branch to test it without pushing to the shared refresh branch; only main can push catalogue changes.
  - Keep the obsolete private repository's **Refresh YouTube Catalogue** workflow disabled; this Pages repository is the sole source of the website refresh.
  - The importer retries `yt-dlp` up to three times before failing.
  - If `yt-dlp` still fails, the workflow log should now include the underlying `yt-dlp` stderr/stdout instead of only a Python traceback.
  - If `yt-dlp` fails, the importer tries a live YouTube page fallback before considering any local HTML fallback.
  - The live-page fallback reads structured video tiles from the selected Videos tab, including the current icon-based view counts and duration badges. It requires overlap with a prior catalogue before merging older entries; if there is no overlap, do a full API backfill rather than imply complete coverage.

### Drive article sync

- Name: `sync-drive-articles`
- Trigger: Codex automation scans the publishing inbox on a recurring cadence
- Source: `scripts/sync-drive-articles.py`
- Inputs:
  - Dedicated Drive folder: `https://drive.google.com/drive/folders/18Gti79TcNumQ2spebP1Ogi-de1CAHkuc`
  - Section folders named `on life`, `on data`, and `on business`
  - Life story folder named `my life story`
  - Google Docs with front matter including `status: ready`
- Outputs:
  - `essays/*.html`
  - `life-story-timeline.html`
  - `content/essay-metadata.csv`
  - `content/drive-article-map.json`
  - refreshed essay archive pages
- Notes:
  - Draft docs are ignored unless `status` is `ready`, `publish`, or `published`.
  - Mapped docs are filtered by Drive `modifiedTime` before any doc export, so unchanged files are skipped quickly.
  - The tracking map stores Google Doc IDs so reruns update the same essay instead of duplicating it.
  - New Drive docs cannot overwrite existing manual essays or metadata rows unless an explicit Doc ID mapping already exists.
  - The script appends `- dr. calculus` if the imported article body does not already include it.
- Rollback:
  - Restore generated essay files, metadata, map, and archive pages from version control.

## 2) Repository automations (GitHub Actions)

### Weekly YouTube catalogue PR

- Name: `youtube-catalogue-refresh`
- Trigger:
  - scheduled weekly on Monday
  - manual `workflow_dispatch`
- Source: `.github/workflows/youtube-catalogue-refresh.yml`
- Behavior:
  - installs `yt-dlp`
  - refreshes `content/youtube-catalogue.json`
  - rerenders `youtube-cv-timeline.html`
  - opens or updates a PR on branch `codex/youtube-catalogue-refresh`
- Why:
  - keeps `main` protected from silent content changes
  - matches the repo rule of reviewing updates through PRs
- Rollback:
  - disable or delete `.github/workflows/youtube-catalogue-refresh.yml`
  - manually edit or restore `content/youtube-catalogue.json` and `youtube-cv-timeline.html`

## 3) Runtime automations (in-browser)

### Shared newsletter + rating renderer

- Name: `shared-page-enhancements`
- Trigger: `DOMContentLoaded`
- Source: `script.js` (uses values in `site-config.js`)
- Behavior:
  - Injects shared newsletter copy/labels (`.js-newsletter-*`).
  - Renders the first four configured real essay links (`.js-more-essays`), excluding the current article on essay pages.
  - Enables interactive essay rating with localStorage state (`.js-essay-rating`).
- Rollback:
  - Remove script includes from pages or remove specific renderer calls in `script.js`.

### Quote emphasis

- Name: `quoted-text-bold`
- Trigger: `DOMContentLoaded`
- Source: `script.js` + `.quoted-text` style in `styles.css`
- Behavior:
  - Finds text wrapped in double quotes and wraps it in `<strong class="quoted-text">...</strong>`.
- Constraints:
  - Skips links, code, script/style/input-like elements.
- Rollback:
  - Remove `boldQuotedText()` from `script.js` and delete `.quoted-text` rule in `styles.css`.

## 4) Change Checklist (for future automations)

When adding a new automation, document:

1. Name and owner.
2. Trigger (manual, on build, on page load, scheduled).
3. Exact command or file/function source.
4. Inputs and outputs.
5. Failure mode and rollback steps.
