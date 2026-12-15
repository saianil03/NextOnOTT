# NextOnOTT — 6x Daily Auto-Scraping OTT & Theatre Release Tracker

## 3-Step Free Deployment (GitHub Pages + 4-Hourly Scraper)
1. Create a new public GitHub repository and upload all files from this folder (including `.github/workflows/daily-scrape.yml`).
2. Enable **Settings → Pages → Deploy from a branch (`main` / root)**. Your live site will load `index.html` and automatically read `data/movies.json`, `data/theatres.json`, and `data/cast_photos.json`.
3. (Optional, recommended for official posters, cast, and plot) Add a free [TMDB API key](https://www.themoviedb.org/settings/api) under **Settings → Secrets and variables → Actions → New repository secret** named `TMDB_API_KEY`.

## Automated Schedule (6 Times Daily — Every 4 Hours)
GitHub Actions runs `scraper.py` **6 times a day in equal 4-hour intervals** (`cron: '0 */4 * * *'`):
- **UTC**: `00:00`, `04:00`, `08:00`, `12:00`, `16:00`, `20:00`
- **Dubai (GST, UTC+4)**: `04:00`, `08:00`, `12:00`, `16:00`, `20:00`, `00:00`

Each run discovers newly announced OTT releases, scrapes 4-source-verified upcoming theatre releases, refreshes cast portraits, and commits updated `data/*.json` files automatically. You can also trigger a manual run anytime from the **Actions** tab via `workflow_dispatch`.
