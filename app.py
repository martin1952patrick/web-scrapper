import io
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import pandas as pd
import requests
import streamlit as st
from bs4 import BeautifulSoup

APP_DIR = Path(__file__).parent
CONFIG_DIR = APP_DIR / "configs"
OUTPUT_DIR = APP_DIR / "output"
CONFIG_DIR.mkdir(exist_ok=True)
OUTPUT_DIR.mkdir(exist_ok=True)

APP_VERSION = "2.0"
USER_AGENT = "ProfileMetadataExtractor/2.0 (+https://example.com/contact; authorised research)"

# Collects public listing metadata and phone numbers only where the page
# explicitly identifies the number as a business/office/company contact.
# Do not harvest phone numbers from individual/personal profile contact fields.
FIELD_LABELS = {
    "display_name": "Display name",
    "listing_badges": "Listing badges (e.g. Premium, VIP, Verified)",
    "general_category": "General listing category",
    "sub_location": "Sub-location / neighbourhood",
    "estate_area": "Estate / area",
    "city_county": "City / town / county",
    "country": "Country",
    "availability": "General availability category",
    "languages": "Languages listed",
    "services": "Services / offerings listed",
    "business_phone": "Public business phone",
    "rating": "Public rating",
    "review_count": "Review count",
    "photo_count": "Photo count",
    "video_available": "Video available (yes/no)",
}
MULTI_FIELDS = {"listing_badges", "availability", "languages", "services", "business_phone"}


def load_configs():
    configs = {}
    for path in sorted(CONFIG_DIR.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("domain") and isinstance(data.get("fields"), dict):
                configs[path.stem] = data
        except (OSError, json.JSONDecodeError):
            continue
    return configs


def host_for(url):
    return (urlparse(url).hostname or "").lower().rstrip(".")


def robots_allowed(url, user_agent):
    parsed = urlparse(url)
    robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
    try:
        response = requests.get(robots_url, headers={"User-Agent": user_agent}, timeout=10)
        response.raise_for_status()
        parser = RobotFileParser()
        parser.set_url(robots_url)
        parser.parse(response.text.splitlines())
        return parser.can_fetch(user_agent, url), robots_url
    except requests.RequestException:
        # Fail closed if robots.txt cannot be checked.
        return False, robots_url


def extract_values(soup, selector):
    if not selector:
        return []
    try:
        elements = soup.select(selector)
    except Exception as exc:
        raise ValueError(f"Invalid CSS selector '{selector}': {exc}") from exc
    values = []
    for element in elements:
        value = element.get_text(" ", strip=True)
        if value and value not in values:
            values.append(value)
    return values


def extract_business_phones(soup, selector):
    """Extract only numbers with explicit business/office contact labelling."""
    if not selector:
        return []
    try:
        elements = soup.select(selector)
    except Exception as exc:
        raise ValueError(f"Invalid CSS selector '{selector}': {exc}") from exc

    values = []
    business_terms = ("business", "office", "company", "store", "shop", "branch")
    for element in elements:
        context_parts = []
        current = element
        # Check the selected element and nearby semantic labels, not the whole page.
        for _ in range(3):
            if current is None:
                break
            context_parts.extend([
                str(current.get("aria-label", "")),
                str(current.get("title", "")),
                str(current.get("data-label", "")),
                " ".join(current.get("class", [])) if current.get("class") else "",
            ])
            if current.name == "label":
                context_parts.append(current.get_text(" ", strip=True))
            current = current.parent

        context = " ".join(context_parts).lower()
        if not any(term in context for term in business_terms):
            continue

        value = element.get_text(" ", strip=True)
        if not value:
            href = element.get("href", "")
            if href.lower().startswith("tel:"):
                value = href[4:].strip()
        if value and value not in values:
            values.append(value)
    return values


def extract_field(soup, key, selector):
    values = extract_business_phones(soup, selector) if key == "business_phone" else extract_values(soup, selector)
    if key in MULTI_FIELDS:
        return " | ".join(values)
    if key == "photo_count":
        return len(soup.select(selector)) if selector else 0
    if key == "video_available":
        return bool(soup.select(selector)) if selector else False
    return values[0] if values else ""


def extract_one(url, config, session, delay):
    allowed, robots_url = robots_allowed(url, USER_AGENT)
    if not allowed:
        return {
            "Source URL": url,
            "Fetched at (UTC)": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "Extraction status": f"Skipped: robots.txt disallows access or could not be checked ({robots_url})",
        }

    response = session.get(url, timeout=20)
    response.raise_for_status()
    content_type = response.headers.get("Content-Type", "")
    if "text/html" not in content_type.lower():
        raise ValueError(f"Expected an HTML page, received: {content_type or 'unknown content type'}")

    soup = BeautifulSoup(response.text, "html.parser")
    row = {
        "Source URL": url,
        "Fetched at (UTC)": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "Extraction status": "OK",
    }
    configured_fields = config.get("fields", {})
    for key, label in FIELD_LABELS.items():
        selector = configured_fields.get(key, "")
        row[label] = extract_field(soup, key, selector)

    time.sleep(delay)
    return row


st.set_page_config(page_title="Public Listing Metadata Extractor", page_icon="📋", layout="wide")
st.title("Public Listing Metadata Extractor")
st.caption("Collects a consistent set of non-sensitive metadata from websites you are authorised to access.")

configs = load_configs()
if not configs:
    st.warning("No valid site configurations found. Add a JSON file under the configs folder.")
    st.stop()

site = st.selectbox("Choose website configuration", list(configs.keys()))
config = configs[site]
configured_domain = str(config.get("domain", "")).lower().strip()
st.write("Configured domain:", configured_domain)

st.info(
    "Use only sites and data for which you have permission and a lawful basis. "
    "The extractor collects public listing metadata and explicitly labelled business/office phone "
    "numbers only. It does not harvest phone numbers from individual/personal profile contact fields, "
    "email addresses, personal demographics, ethnicity, intimate/body details, explicit service "
    "descriptions, or profile media. It does not log in or bypass CAPTCHAs, "
    "paywalls, access controls, or rate limits. robots.txt is checked for every page."
)

with st.expander("Fields this extractor can collect", expanded=False):
    st.write(", ".join(FIELD_LABELS.values()))

uploaded = st.file_uploader("Upload a CSV or Excel file containing a URL column", type=["csv", "xlsx"])
pasted = st.text_area("Or paste authorised profile/listing URLs (one per line)", height=130)
delay = st.slider("Delay between pages (seconds)", min_value=3, max_value=20, value=7)
run = st.button("Start extraction", type="primary")

if run:
    urls = []
    try:
        if uploaded:
            input_df = pd.read_csv(uploaded) if uploaded.name.lower().endswith(".csv") else pd.read_excel(uploaded)
            url_column = next((col for col in input_df.columns if str(col).strip().lower() == "url"), None)
            if url_column is None:
                st.error("Input file must contain a column named URL.")
                st.stop()
            urls.extend(input_df[url_column].dropna().astype(str).tolist())
    except Exception as exc:
        st.error(f"Could not read the uploaded file: {exc}")
        st.stop()

    urls.extend(line.strip() for line in pasted.splitlines() if line.strip())
    urls = list(dict.fromkeys(urls))
    if not urls:
        st.error("Upload a URL file or paste at least one URL.")
        st.stop()

    expected_host = configured_domain.removeprefix("https://").removeprefix("http://").split("/")[0].lower()
    invalid = [url for url in urls if urlparse(url).scheme not in {"http", "https"} or host_for(url) != expected_host]
    if invalid:
        st.error(f"{len(invalid)} URL(s) do not match the configured host ({expected_host}). Check the URLs and site configuration.")
        st.stop()

    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml"})
    results = []
    progress = st.progress(0)
    status = st.empty()
    for index, url in enumerate(urls, start=1):
        status.write(f"Processing {index}/{len(urls)}")
        try:
            results.append(extract_one(url, config, session, delay))
        except Exception as exc:
            results.append({
                "Source URL": url,
                "Fetched at (UTC)": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "Extraction status": f"Error: {type(exc).__name__}: {exc}",
            })
        progress.progress(index / len(urls))

    output_df = pd.DataFrame(results)
    excel_buffer = io.BytesIO()
    with pd.ExcelWriter(excel_buffer, engine="openpyxl") as writer:
        output_df.to_excel(writer, index=False, sheet_name="Listings")
        worksheet = writer.sheets["Listings"]
        worksheet.freeze_panes = "A2"
        worksheet.auto_filter.ref = worksheet.dimensions
        for column in worksheet.columns:
            width = min(max(len(str(cell.value or "")) for cell in column) + 2, 55)
            worksheet.column_dimensions[column[0].column_letter].width = width
    excel_buffer.seek(0)

    csv_data = output_df.to_csv(index=False).encode("utf-8-sig")
    st.success(f"Finished processing {len(urls)} URL(s).")
    left, right = st.columns(2)
    with left:
        st.download_button(
            "Download Excel workbook",
            data=excel_buffer,
            file_name=f"{site}_listing_metadata.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
    with right:
        st.download_button(
            "Download CSV",
            data=csv_data,
            file_name=f"{site}_listing_metadata.csv",
            mime="text/csv",
        )
    st.dataframe(output_df, use_container_width=True)
