# Website Profile Research Scraper

A Streamlit application for discovering and extracting profile records from websites that you own or are explicitly authorised to process, with the required consent for personal information.

## Features

- Start from a homepage or directory URL; no need to paste every profile URL.
- Crawls same-host internal links and pagination across different URL structures; profile URL regex is optional rather than required.
- Detects likely profile links using URL depth, numeric ID segments, and profile-card/link context, so nested paths do not need a fixed keyword.
- Reports attempted/fetched pages, links examined, regex matches, automatic matches, robots/access skips, and fetch errors separately.
- Deduplicates profile URLs and processes up to 200 profiles per run.
- Per-website JSON configurations for discovery patterns and CSS selectors.
- Extracts display name, category, location, description, services, phone, languages, rating, review count, photo count, and video availability.
- Reports directory pages explored, profile URLs discovered, profiles processed, missing fields, and errors separately.
- CSV and Excel exports, including a discovery diagnostics sheet.
- Checks robots.txt and does not bypass logins, CAPTCHAs, paywalls, or access controls.

## Install and run

```bash
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# Linux / WSL:
source .venv/bin/activate

pip install -r requirements.txt
streamlit run app.py
```

## First run

1. Select **Add / edit website**.
2. Enter a configuration name and the website hostname.
3. Enter a homepage or directory URL.
4. The **Profile URL pattern** is optional. Leave it blank to use automatic detection across different URL structures. If the site has a reliable profile path, you may add a regex as an additional match rule; it is not the only way a profile link can be discovered.
5. Expand **Discovery and extraction selectors** and adjust the CSS selectors to match the website's directory links and profile-page fields.
6. Save the configuration. It will be available in the saved website list next time.
7. Confirm that you own the site or have written authorisation and the required consent, then click **Discover and extract profiles**.

## Discovery behaviour

- Only same-host HTTP/HTTPS links are followed.
- Same-host internal links are explored up to the configured page limit and crawl depth; common account, admin, and utility paths are skipped.
- Profile candidates are identified by the optional regular expression OR automatic URL-shape/profile-card heuristics. Deeply nested paths and numeric-ID paths are supported.
- Pagination links are prioritised. Duplicate URLs are removed before processing.
- Duplicate profile URLs are removed.
- A run is capped at 200 profile URLs.
- If zero profiles are found, check the fetched-page and links-examined counters first. A site that builds links only with JavaScript, requires a login, or blocks the crawler may not expose discoverable profile URLs in its public HTML. The scraper does not bypass those restrictions.

Automatic discovery supports varied URL patterns, but no crawler can guarantee discovery on every site: JavaScript-only navigation and inaccessible pages require an authorised browser-based workflow. Test a small run and review the discovery report before processing the full 200.

## Output fields

Display name, category, location, description, services, phone, languages, rating, review count, photo count, and video availability.

Field selectors are CSS selectors, one per line. The first selector that returns a value is used. For phone extraction, configure selectors that target the site's explicit contact field rather than a general page text container.

## Privacy and access

Use only websites and records you own or are explicitly authorised to process, with documented consent where personal information is involved. You are responsible for applicable privacy laws, retention, and the website's terms. The scraper respects robots.txt and does not attempt to evade access restrictions.
