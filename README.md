# Website Profile Research Scraper

A Streamlit application for discovering and extracting profile records from websites that you own or are explicitly authorised to process, with the required consent for personal information.

## Features

- Start from a homepage or directory URL; no need to paste every profile URL.
- Crawls same-host internal links and pagination across different URL structures; profile URL regex is optional rather than required.
- Detects likely profile links using URL depth, numeric ID segments, and profile-card/link context, so nested paths do not need a fixed keyword.
- Reports attempted/fetched pages, links examined, regex matches, automatic matches, robots/access skips, and fetch errors separately.
- Deduplicates profile URLs and processes up to 200 profiles per run.
- Per-website JSON configurations for discovery patterns and CSS selectors.
- Exports each profile using NairobiSpot-friendly column labels, including **Name**, **Phone number**, **Category**, **Location fields**, **Services**, and photo metadata.
- Extracts at most one valid mobile number from explicit public contact fields per profile. It validates the number and mobile line type, normalizes it to international E.164 format, and excludes landlines, ambiguous fixed/mobile ranges, and duplicate numbers on the same page. Local numbers use the profile country or the configurable default phone region (KE by default).
- Downloads images from configured galleries, common sliders, picture sources and CSS background galleries, subject to robots.txt and image validation.
- If a profile page contains no usable photos in its ordinary HTML, automatically renders that page with Playwright to expose JavaScript-generated and scroll-lazy-loaded gallery URLs. Browser-rendered image bytes are still downloaded separately through the robots.txt-aware image downloader.
- Optional, quality-first removal of the user's own watermark text: OCR searches for configured exact watermark text at variable image positions, then uses small-area OpenCV inpainting. It does not blur or crop whole corners. Uncertain detections and large masks are left unchanged.
- Original source image bytes are retained until processing completes; the processed derivative is used for Excel embedding. The source website's original file is never overwritten.
- Embeds each profile's first successfully downloaded gallery image in column S on the same profile row. The **Photos** worksheet lists and embeds every downloaded image with its source profile URL and image URL.
- Limits photo downloads to 10 images per profile, 2 MB per image, and 25 MB total across the entire workbook.
- CSV export contains the same 20-column structure; its Photos column is blank because CSV cannot contain embedded images. The Excel workbook contains the actual photographs.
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
playwright install chromium

# Optional: required only when enabling owned-watermark OCR removal
# Ubuntu / WSL:
sudo apt-get update
sudo apt-get install -y tesseract-ocr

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

## General-purpose extraction strategy

Extraction is intentionally domain-agnostic; the configured domain is used to scope crawling, not to select a hard-coded extraction implementation. For each profile field, the scraper applies the saved CSS selectors first, then checks common Schema.org JSON-LD profile data and explicit label/value layouts such as definition lists, tables, and labelled sibling elements. Age is accepted only when explicitly stated as an adult age; date of birth is never used to calculate age. Phone values from structured data and labelled fields still pass the same international validity and mobile-line checks.

Photo extraction respects configured gallery selectors and also detects common slider/gallery containers, `<picture>` sources, CSS background images, linked originals, and lazy-loading attributes. If the ordinary HTML contains no downloadable photos, Playwright renders the profile and scrolls the page to trigger JavaScript/lazy-loaded galleries. Browser rendering does not bypass login, CAPTCHA, access controls or robots.txt; image bytes are fetched separately and checked against robots.txt. Download-time image validation rejects decorative assets and unreadable/low-resolution files. No heuristic can identify every site's intended profile photo perfectly, so review a small sample and add selectors for unusual layouts.

## Output schema and photos

The **Profiles** worksheet and CSV use this exact column order:

1. Source URL
2. Fetched at (UTC)
3. Extraction status
4. Name
5. Listing badges
6. Category
7. Sub-location
8. Estate / area
9. City / town / county
10. Country
11. Availability
12. Languages
13. Services
14. Phone number
15. Public rating
16. Review count
17. Photo count
18. Video available (yes/no)
19. Photos (Excel column S; the profile's primary image is embedded in the same row)
20. Photo URLs

The first successfully downloaded image is embedded in column S. The **Photos** worksheet lists and embeds every downloaded image, including the primary image, with its source profile URL and optional source image URL for traceability. The **Photo URLs** column contains a semicolon-separated list for each profile. CSV cannot contain embedded image data.

The phone field contains no more than one validated mobile number per profile, formatted in E.164 form. The scraper excludes landlines and ambiguous fixed/mobile classifications. Set **Default phone country (ISO code)** in the selector expander for local numbers when a profile does not identify its country; the default is KE.

Field selectors are CSS selectors, one per line. The first selector that returns a value is used. Configure the **Photo gallery image selectors** to target the listing's own gallery rather than avatars, logos, or unrelated page images. Photo downloads follow robots.txt, accept only valid image responses, and are bounded by per-image, per-profile, and per-workbook limits.

## Privacy and access

Use only websites and records you own or are explicitly authorised to process, with documented consent where personal information is involved. You are responsible for applicable privacy laws, retention, and the website's terms. The scraper respects robots.txt and does not attempt to evade access restrictions.


## Optional owned-watermark removal

In the **Owned watermark processing** section, enable **Remove my own watermark from downloaded photos** and enter the exact text printed in your own watermark (comma-separated if you use more than one spelling). The defaults include `nairobispot.com` and `nairobisport.com`.

This uses Tesseract OCR to locate matching text regardless of its position, then applies a small OpenCV Telea inpaint around the detected glyphs. It is deliberately conservative: it requires a confident OCR match, skips very large detected regions, and leaves the original image unchanged when OCR is unavailable or uncertain. It may not detect logos, symbols, translucent marks, or heavily stylised text. Inpainting cannot recover hidden original detail perfectly, especially where a watermark overlaps a face or complex texture. Review a small sample before processing a large batch.

The optional OCR system executable must be installed separately (for Ubuntu/WSL: `sudo apt-get install -y tesseract-ocr`). Python packages are installed through `pip install -r requirements.txt`. The scraper never alters the source website image; it processes a downloaded copy for the workbook.


## NairobiSpot Import Centre (Option C)

The app includes a separate **NairobiSpot Import Centre** below the scraper workflow.
It accepts the generated Excel workbook (including the **Profiles** and **Photos**
worksheets), checks the required **Source URL** and **Name** columns, limits an import
to 200 rows, flags missing names/invalid source URLs and duplicate source URLs within
the workbook, maps workbook fields to NairobiSpot's `ClientProfile` JSON fields, and
shows a preview before submission.

### Option C workflow

1. The scraper reads the **Profiles** and **Photos** worksheets and converts each row to the JSON contract expected by NairobiSpot.
2. The protected Next.js endpoint validates the JSON and inserts staging rows into `scraped_imports`, deduplicating by source URL.
3. The Import Centre extracts the actual photographs embedded in the Excel Photos worksheet, uploads the image files to NairobiSpot's `listing-media` storage, and stores the resulting HTTPS image URLs with the staged record. The workbook's source URLs remain optional traceability metadata; they are not used as a substitute for image files.
4. Admin reviews the records inside **Admin Dashboard → Manage Clients → Scraped Profiles**.
5. Review approval does not create a seller account or publish a profile. Account creation, owner claims and publication remain separate admin-controlled workflows.

The scraper deliberately does **not** create authentication accounts for people in the
workbook, generate passwords, claim ownership, publish records, or mark listings verified.

### Required NairobiSpot server integration

The Import Centre is the scraper-side client. A matching protected Next.js endpoint must
also be deployed in the NairobiSpot repository:

- `POST https://nairobispot.com/api/admin/import/scraped-profiles`
- Require the dedicated import key in the `x-nairobispot-import-key` header. Configure
  the matching value as `SCRAPED_IMPORT_API_KEY` on the NairobiSpot server and as
  `NAIROBISPOT_IMPORT_TOKEN` in Streamlit secrets or the scraper environment.
- Accept a JSON object containing `batchId` and a `profiles` array. Each profile maps
  `sourceUrl`, `stageName`, `profileData`, and `imageUrls`; the scraper reads both
  worksheets and converts their human-readable headings into NairobiSpot field names.
- Validate the JSON server-side, enforce a 200-profile maximum, deduplicate by source
  URL, and write rows to `scraped_imports`. Image URLs are retained in staging data;
  no seller account or public listing is created by the scraper.
- Enforce `status=unpublished` (or the site's equivalent), `claimed=false`,
  `verified=false`, and `create_auth_accounts=false`; do not trust client flags alone.
- Return a JSON result containing an import/batch ID and counts for created, duplicate,
  rejected and failed rows.
- Provide a separate owner-initiated claim flow in NairobiSpot: authenticated owner
  verifies their phone/email, requests a claim, and an admin approves the association
  with the existing profile.

The NairobiSpot staging API stores imported rows in `scraped_imports`; the admin review
interface is available inside **Admin Dashboard → Manage Clients → Scraped Profiles**.
Never put a Supabase service-role key in this Streamlit app. Use only the dedicated,
revocable import token.
