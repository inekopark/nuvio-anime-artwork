# Seasonal anime artwork drafts

This workflow reuses the approved V3 perspective wall renderer and conservative title-artwork matching. It runs at approximately 10:17 AM Manila time on January 10, April 10, July 10 and October 10. It can also run manually from Actions.

## One-time setup

1. In repository Settings → Secrets and variables → Actions, add `TMDB_READ_ACCESS_TOKEN` (required) and `FANART_API_KEY` (recommended; optional). Use existing provider credentials, not GitHub credentials. Never place them in a file or a PR.
2. Under Settings → Actions → General, enable **Allow GitHub Actions to create and approve pull requests** if you want the scheduled workflow to open review PRs. The workflow does not approve or merge them. Alternatively, run manually with the PR option unchecked and download the review artifact.
3. In Actions, open **Seasonal anime artwork drafts**, select Run workflow, and use the default settings or select one target. Check the run's `seasonal-review` artifact, particularly the numbered sheets and manifest.
4. If the result looks correct, mark the draft PR ready, then merge it. The existing Nuvio backdrop URLs are stable, so no JSON import is needed for these two artwork refreshes.

## Safety and scope

- Only `v3/anime-discover/backdrops/this-season.webp` and `v3/anime-discover/backdrops/upcoming.webp` are eligible for replacement. The workflow opens a **draft PR**; it never publishes to `main` without review.
- The next season uses explicit release dates; if fewer than 12 verified distinct art cards are available or retrieval fails, that target is not replaced. The approved evergreen Upcoming backdrop remains valid.
- This does not refresh collection covers, create annual archive folders, or edit catalog automation. Existing archive art remains permanent. The anime catalogs themselves are live and belong to AIOMetadata.
- GitHub can delay schedules, and in public repositories scheduled workflows may be disabled after 60 days of inactivity. Re-enable the workflow in Actions if needed.
- No live provider run has been verified until the repository secrets are configured and the workflow is manually tested.
