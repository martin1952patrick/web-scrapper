# Public Listing Metadata Extractor (authorised sources only)

A local Streamlit application for extracting a consistent set of non-sensitive metadata from multiple public listing/profile pages on one configured domain. It exports Excel and CSV.

## What it collects

Each output row includes the source URL, UTC fetch time, extraction status, and these configurable fields:

- Public display name
- Listing badges (for example Premium, VIP, Verified, Featured)
- General listing category
- Sub-location / neighbourhood, estate / area, city / town / county, and country
- General availability category
- Languages listed
- Public rating and review count
- Photo count and whether a video is present (presence only; no media is downloaded)

The extractor deliberately does **not** collect phone numbers, email addresses, personal demographics, ethnicity, intimate/body details, explicit service descriptions, profile images, or video files. Keep collection to the minimum necessary and use only data for which you have permission and a lawful basis.

## Important limitations

- This is a configurable extractor, not a universal scraper. Each website has a different HTML structure, so each site needs its own CSS selectors.
- Check the site's terms and obtain authorisation where required. Respect privacy laws and provide appropriate notice and correction/removal channels.
- The app checks `robots.txt` for every page and skips a page if access is disallowed or the robots file cannot be checked.
- It does not log in, bypass access controls, CAPTCHAs, paywalls, or rate limits.
- It makes requests slowly (default 7 seconds between pages) and uses a descriptive user agent. Update the contact URL in `app.py` before real use.
- The configured hostname must match every submitted URL exactly.

## Setup (Windows)

1. Install Python 3.10 or newer.
2. Open Command Prompt in this folder.
3. Run:

   ```bash
   py -m venv .venv
   .venv\\Scripts\\activate
   pip install -r requirements.txt
   streamlit run app.py
   ```

## Configure a website

1. Copy `configs/example_directory.json` and rename the copy, e.g. `my_site.json`.
2. Set `domain` to the exact hostname, e.g. `directory.example`.
3. Set CSS selectors in `fields`. The supported keys are fixed; only configure the fields listed below.

| Config key | Meaning | Multiple values |
|---|---|---|
| `display_name` | Public display name | First match |
| `listing_badges` | Listing tier / public verification badges | Yes |
| `general_category` | Broad, non-sensitive category | First match |
| `sub_location` | Neighbourhood / sub-location | First match |
| `estate_area` | Estate / area | First match |
| `city_county` | City, town, or county | First match |
| `country` | Country | First match |
| `availability` | General availability categories | Yes |
| `languages` | Languages listed | Yes |
| `rating` | Public rating | First match |
| `review_count` | Public review count | First match |
| `photo_count` | Number of matching photo elements | Count |
| `video_available` | Whether a matching video element exists | Yes/no |

Example:

```json
{
  "domain": "directory.example",
  "fields": {
    "display_name": "h1.profile-name",
    "listing_badges": ".badge",
    "general_category": ".listing-category",
    "sub_location": ".profile-neighbourhood",
    "estate_area": ".profile-area",
    "city_county": ".profile-city",
    "country": ".profile-country",
    "availability": ".availability-tag",
    "languages": ".language-tag",
    "rating": ".rating-value",
    "review_count": ".review-count",
    "photo_count": ".gallery img",
    "video_available": ".profile-video"
  }
}
```

Use selectors for fields that are genuinely present and authorised on the target website. Leave unsupported selectors blank. Do not configure selectors to extract prohibited personal or intimate information.

## Input and output

- Upload CSV or Excel with a column named `URL`, or paste URLs one per line.
- All URLs in a run must belong to the selected configured hostname.
- Export results as Excel (`.xlsx`) or CSV (`.csv`).
- Failed or disallowed pages remain in the output with an extraction status so the run is auditable.
