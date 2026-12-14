
# Profile Extractor (authorised sources only)

A small local Streamlit application for processing multiple profile URLs from one configured domain and exporting selected fields to Excel.

## Important limitations
- This is a configurable starter tool, not a universal scraper. Each website has a different HTML structure, so each site needs its own CSS-selector configuration.
- Use only on websites and data for which you have permission and a lawful basis. Check the site's terms and obtain authorisation where required.
- The app checks `robots.txt` and skips a page if access is disallowed or the robots file cannot be checked.
- It does not log in, bypass access controls, CAPTCHAs, paywalls, or rate limits.
- Image downloading is off by default. Enable it only when you have permission to reproduce the images. Images are saved unchanged; watermarks are not removed.
- Do not collect sensitive personal information. Provide a privacy notice and a way for people to correct or remove information where applicable.
- Models.com has been identified in this conversation as restricting automated scraping. Do not use this tool on Models.com unless you obtain permission or an authorised feed/API.

## Setup (Windows)
1. Install Python 3.10 or newer.
2. Extract this ZIP into a folder.
3. Open Command Prompt in that folder.
4. Run:
   ```bash
   py -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   streamlit run app.py
   ```
5. The app opens in your browser at the local address shown by Streamlit.

## Configure a website
1. Copy `configs/example_directory.json` and rename the copy, e.g. `my_site.json`.
2. Set `domain` to the exact hostname, e.g. `directory.example`.
3. Set CSS selectors for fields present on pages you are authorised to process:
   - `fields`: map Excel column names to CSS selectors.
   - `image_selector`: selector for an image element, if image downloading is authorised.
4. Save the JSON file and restart the app.

Example:
```json
{
  "domain": "directory.example",
  "fields": {
    "Name": "h1",
    "Role": ".role",
    "Description": ".bio"
  },
  "image_selector": ".main-photo img"
}
```

## Input file
Upload CSV or Excel with a column named `URL`, or paste URLs one per line. All URLs in one run must belong to the selected domain.

## Output
The app creates an Excel workbook with one row per URL, source URL, extraction status, selected fields, image URL, and (if enabled) local image path.
