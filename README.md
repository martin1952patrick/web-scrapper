# Website Profile Research Scraper

A Streamlit application for discovering and extracting profile records from websites that you own or are explicitly authorised to process, with the required consent for personal information.

## Features

- Start from a homepage or directory URL; no need to paste every profile URL.
- Crawls same-host internal links and pagination across different URL structures; profile URL regex is optional rather than required.
- Detects likely profile links using URL depth, numeric ID segments, and profile-card/link context, so nested paths do not need a fixed keyword.
- Reports attempted/fetched pages, links examined, regex matches, automatic matches, robots/access skips, and fetch errors separately.
- Deduplicates profile URLs and processes up to 200 profiles per run.
- Per-website JSON configurations for discovery patterns and CSS selectors.
- Exports every profile using the same fixed 18-column master schema: source URL, UTC fetch time, extraction status, display name, listing badges, category, neighbourhood, estate/area, city/town/county, country, availability, languages, services, public business phone, rating, review count, photo count, and video availability.
- Downloads images found in configured profile-gallery selectors, subject to robots.txt and image validation.
- Embeds downloaded photos as actual images in a dedicated **Photos** worksheet, alongside each photo's profile URL and image URL. The **Profiles** worksheet remains exactly 18 columns wide.
- Limits photo downloads to 10 images per profile, 2 MB per image, and 25 MB total per workbook to keep Excel files manageable.
- CSV export contains the 18-column profile table; embedded binary images are included in the Excel workbook.
- Reports directory pages explored, profile URLs discovered, profiles processed, and errors separately.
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

## Output schema and photos

The **Profiles** worksheet and CSV use this exact column order:

1. Source URL
2. Fetched at (UTC)
3. Extraction status
4. Display name
5. Listing badges
6. General listing category
7. Sub-location / neighbourhood
8. Estate / area
9. City / town / county
10. Country
11. General availability category
12. Languages listed
13. Services / offerings listed
14. Public business phone
15. Public rating
16. Review count
17. Photo count
18. Video available (yes/no)

Downloaded gallery images are embedded in the Excel workbook's separate **Photos** worksheet. Each photo row includes the source profile URL and original image URL. CSV cannot contain embedded image data, so use the Excel report when photos are required.

Field selectors are CSS selectors, one per line. The first selector that returns a value is used. Configure the **Photo gallery image selectors** to target the listing's own gallery rather than avatars, logos, or unrelated page images. Photo downloads follow robots.txt, accept only valid image responses, and are bounded by per-image, per-profile, and per-workbook limits.

## Privacy and access

Use only websites and records you own or are explicitly authorised to process, with documented consent where personal information is involved. You are responsible for applicable privacy laws, retention, and the website's terms. The scraper respects robots.txt and does not attempt to evade access restrictions.
