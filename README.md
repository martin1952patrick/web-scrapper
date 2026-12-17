# Website Profile Research Scraper

A Streamlit application for discovering and extracting profile records from websites that you own or are explicitly authorised to process, with the required consent for personal information.

## Features

- Start from a homepage or directory URL; no need to paste every profile URL.
- Follows same-domain directory/category links and pagination, with configurable profile URL matching.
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
4. Set the **Profile URL pattern** so it matches individual profile URLs on that website. For example, if individual profile pages use `/profile/`, use `/profile/`; if they use `/listing/`, use `/listing/`.
5. Expand **Discovery and extraction selectors** and adjust the CSS selectors to match the website's directory links and profile-page fields.
6. Save the configuration. It will be available in the saved website list next time.
7. Confirm that you own the site or have written authorisation and the required consent, then click **Discover and extract profiles**.

## Discovery behaviour

- Only same-host HTTP/HTTPS links are followed.
- Profile links are identified by the configured regular expression against the URL path.
- Directory/category/search links and pagination links are explored up to the configured page limit and crawl depth.
- Duplicate profile URLs are removed.
- A run is capped at 200 profile URLs.
- If zero profiles are found, review the URL pattern and directory-link selectors. The discovery diagnostics show pages that could not be processed.

The generic defaults are starting points, not guaranteed selectors for every website. Each site has a different HTML structure, so tune its saved configuration and test a small run before processing the full 200.

## Output fields

Display name, category, location, description, services, phone, languages, rating, review count, photo count, and video availability.

Field selectors are CSS selectors, one per line. The first selector that returns a value is used. For phone extraction, configure selectors that target the site's explicit contact field rather than a general page text container.

## Privacy and access

Use only websites and records you own or are explicitly authorised to process, with documented consent where personal information is involved. You are responsible for applicable privacy laws, retention, and the website's terms. The scraper respects robots.txt and does not attempt to evade access restrictions.
