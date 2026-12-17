# Business Directory Metadata Extractor

A Streamlit app for extracting public business/organisation directory metadata from pages you are authorised to access.

## Features

- CSV and Excel input, plus pasted URLs.
- Maximum 200 unique URLs per run.
- Domain validation against the selected configuration.
- robots.txt check per origin, cached during each run; inaccessible/unclear robots policy fails closed.
- HTTP retries and clear fetch/extraction diagnostics.
- Optional JavaScript-rendering fallback with Playwright.
- JSON-LD extraction limited to recognised business/organisation schema types.
- Configurable CSS selectors with generic fallbacks.
- Separate fetch method, extraction status, populated-field count and per-field indicators.
- CSV, Excel and field-report CSV exports.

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

## Optional JavaScript rendering

Install Playwright and its Chromium browser:

```bash
pip install playwright
playwright install chromium
```

Then enable **JavaScript rendering fallback** in the app. The browser fallback is used only after normal HTTP fetching fails. It does not bypass logins, CAPTCHAs, paywalls, access controls, or robots.txt restrictions.

## Site configuration

Create a JSON file in `configs/`, based on `configs/example_directory.json`.

- `domain` must be the exact hostname for the target site.
- `fields` maps output fields to one or more CSS selectors.
- A selector can be a string or a list of strings. The first selector returning a value is used.
- Generic fallback selectors and recognised business/organisation JSON-LD are also checked.

The committed example uses `example.com` as a placeholder. Replace it with a domain you are authorised to access and validate selectors against its public business pages.

## Output status meanings

- **OK**: all supported fields were populated.
- **Partial**: at least one supported field was populated, but some were empty.
- **No listing data extracted**: the page fetched, but no supported business/organisation fields matched.
- **Skipped - robots policy**: robots.txt disallowed the URL or could not be checked.
- **Fetch/extraction error**: the request or parsing failed. The diagnostic column contains the reason.

A successful HTTP response is not treated as a successful extraction.

## Data scope

This application is for business and organisation directory information. It does not collect individual personal-profile phone numbers, personal demographics, intimate details, or profile-level service descriptions. Phone numbers are included only when clearly identified as a business/office/company contact or supplied in recognised business JSON-LD. It does not attempt to evade site restrictions.
