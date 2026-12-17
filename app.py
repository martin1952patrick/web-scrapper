import io
import json
import re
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
CONFIG_DIR.mkdir(exist_ok=True)
APP_VERSION = "3.0"
USER_AGENT = "PublicBusinessDirectoryMetadataExtractor/3.0"
MAX_URLS = 200
TIMEOUT = (10, 30)
RETRIES = 2

# Designed for public business/organisation directory pages, not individual
# personal profiles. Phone numbers are retained only when clearly labelled as
# a business/office/company contact or supplied as a business telephone field.
FIELDS = {
    "business_name": "Business / organisation name",
    "category": "Business category",
    "address": "Public business address",
    "locality": "Town / locality",
    "region": "County / region",
    "country": "Country",
    "business_phone": "Public business telephone",
    "rating": "Public rating",
    "review_count": "Public review count",
    "opening_hours": "Public opening hours",
    "photo_count": "Public image count",
    "video_available": "Public video available",
}
MULTI_FIELDS = {"opening_hours"}
FALLBACK_SELECTORS = {
    "business_name": ["h1", "[itemprop='name']", ".business-name", ".listing-name"],
    "category": ["[itemprop='category']", ".business-category", ".category"],
    "address": ["[itemprop='streetAddress']", "address", ".business-address"],
    "locality": ["[itemprop='addressLocality']", ".locality", ".city"],
    "region": ["[itemprop='addressRegion']", ".region", ".county"],
    "country": ["[itemprop='addressCountry']", ".country"],
    "rating": ["[itemprop='ratingValue']", "[aria-label*='rating' i]", ".rating-value"],
    "review_count": ["[itemprop='reviewCount']", "[itemprop='ratingCount']", ".review-count"],
    "opening_hours": ["[itemprop='openingHours']", ".opening-hours"],
    "photo_count": ["[itemprop='image']", ".business-gallery img", ".listing-gallery img"],
    "video_available": ["video", "iframe[src*='youtube']", "iframe[src*='vimeo']"],
}
BUSINESS_TYPES = {
    "localbusiness", "organization", "corporation", "store", "restaurant",
    "professionalservice", "automotivebusiness", "medicalbusiness",
    "financialservice", "foodestablishment", "lodgingbusiness",
}
BUSINESS_PHONE_WORDS = ("business", "office", "company", "organisation", "organization", "store", "shop", "branch")


def now_utc():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def host_for(url):
    return (urlparse(url).hostname or "").lower().rstrip(".")


def normalize_domain(value):
    value = str(value or "").strip().lower()
    if "://" in value:
        value = urlparse(value).hostname or ""
    return value.split("/")[0].split(":")[0].rstrip(".")


def load_configs():
    configs = {}
    for path in sorted(CONFIG_DIR.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and normalize_domain(data.get("domain")):
                configs[path.stem] = data
        except (OSError, json.JSONDecodeError):
            continue
    return configs


def selector_list(value):
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    return []


def select_text(soup, selectors):
    for selector in selector_list(selectors):
        try:
            nodes = soup.select(selector)
        except Exception:
            continue
        for node in nodes:
            value = node.get("content") or node.get("datetime") or node.get_text(" ", strip=True)
            if value and str(value).strip():
                return str(value).strip()
    return ""


def iter_jsonld(soup):
    for tag in soup.select('script[type="application/ld+json"]'):
        raw = tag.string or tag.get_text()
        if not raw:
            continue
        try:
            data = json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            continue
        stack = data if isinstance(data, list) else [data]
        while stack:
            item = stack.pop(0)
            if isinstance(item, list):
                stack.extend(item)
            elif isinstance(item, dict):
                graph = item.get("@graph")
                if isinstance(graph, list):
                    stack.extend(graph)
                yield item


def type_names(item):
    value = item.get("@type", [])
    return [str(v).lower().split("/")[-1] for v in (value if isinstance(value, list) else [value])]


def business_jsonld(soup):
    for item in iter_jsonld(soup):
        if set(type_names(item)) & BUSINESS_TYPES:
            return item
    return {}


def jsonld_address(item):
    address = item.get("address", {})
    if isinstance(address, str):
        return address
    if not isinstance(address, dict):
        return ""
    parts = [address.get(k) for k in ("streetAddress", "addressLocality", "addressRegion", "postalCode", "addressCountry")]
    return ", ".join(str(p).strip() for p in parts if p)


def jsonld_value(item, key):
    value = item.get(key, "")
    if isinstance(value, dict):
        return value.get("name") or value.get("value") or ""
    if isinstance(value, list):
        return " | ".join(str(v.get("name") if isinstance(v, dict) else v) for v in value if v)
    return str(value) if value is not None else ""


def business_phone_from_page(soup, config):
    # Explicit selectors are still checked for semantic business context.
    configured = selector_list(config.get("fields", {}).get("business_phone"))
    candidates = []
    for selector in configured + ['[itemprop="telephone"]', '[aria-label*="business phone" i]',
                                  '[aria-label*="office phone" i]', '.business-phone', '.office-phone']:
        try:
            candidates.extend(soup.select(selector))
        except Exception:
            continue
    found = []
    for node in candidates:
        parent_text = " ".join(node.parent.stripped_strings) if node.parent else ""
        semantic = " ".join([
            str(node.get("aria-label", "")), str(node.get("title", "")),
            str(node.get("itemprop", "")), str(node.get("class", "")), parent_text[:300]
        ]).lower()
        # Exclude profile/contact-card contexts unless explicitly marked as a
        # business/organisation contact. Do not infer permission from tel: alone.
        if not any(word in semantic for word in BUSINESS_PHONE_WORDS):
            continue
        value = node.get("content") or node.get_text(" ", strip=True)
        href = node.get("href", "")
        if not value and href.lower().startswith("tel:"):
            value = href[4:]
        value = re.sub(r"\s+", " ", str(value or "")).strip()
        if value and value not in found:
            found.append(value)
    return " | ".join(found)


def meta_content(soup, *properties):
    for prop in properties:
        tag = soup.find("meta", attrs={"property": prop}) or soup.find("meta", attrs={"name": prop})
        if tag and tag.get("content"):
            return tag["content"].strip()
    return ""


def extract_page(soup, config):
    fields = config.get("fields", {}) if isinstance(config.get("fields", {}), dict) else {}
    schema = business_jsonld(soup)
    values = {}

    # Structured data is accepted only from recognised business/organisation
    # schema types; Person/profile schema is deliberately not collected.
    schema_map = {
        "business_name": jsonld_value(schema, "name"),
        "category": jsonld_value(schema, "additionalType") or jsonld_value(schema, "category"),
        "address": jsonld_address(schema),
        "locality": jsonld_value(schema.get("address", {}) if isinstance(schema.get("address"), dict) else {}, "addressLocality"),
        "region": jsonld_value(schema.get("address", {}) if isinstance(schema.get("address"), dict) else {}, "addressRegion"),
        "country": jsonld_value(schema.get("address", {}) if isinstance(schema.get("address"), dict) else {}, "addressCountry"),
        "rating": jsonld_value(schema.get("aggregateRating", {}) if isinstance(schema.get("aggregateRating"), dict) else {}, "ratingValue"),
        "review_count": jsonld_value(schema.get("aggregateRating", {}) if isinstance(schema.get("aggregateRating"), dict) else {}, "reviewCount"),
        "opening_hours": jsonld_value(schema, "openingHours"),
    }

    for key, label in FIELDS.items():
        if key == "business_phone":
            values[label] = business_phone_from_page(soup, config) or jsonld_value(schema, "telephone")
            continue
        selectors = selector_list(fields.get(key)) or FALLBACK_SELECTORS.get(key, [])
        extracted = select_text(soup, selectors)
        if key == "photo_count":
            count = 0
            for selector in selectors:
                try:
                    count = len(soup.select(selector))
                except Exception:
                    continue
                if count:
                    break
            values[label] = count
            continue
        if key == "video_available":
            values[label] = any(bool(soup.select_one(s)) for s in selectors if _valid_selector(s, soup))
            continue
        values[label] = extracted or schema_map.get(key, "")

    # Open Graph fallback is limited to generic site metadata; it is not used
    # to infer or collect personal profile data.
    if not values["Business / organisation name"]:
        og_title = meta_content(soup, "og:site_name")
        if og_title:
            values["Business / organisation name"] = og_title
    return values


def _valid_selector(selector, soup):
    try:
        soup.select_one(selector)
        return True
    except Exception:
        return False


def robots_allowed(url, user_agent, cache):
    parsed = urlparse(url)
    origin = f"{parsed.scheme}://{parsed.netloc}"
    if origin not in cache:
        robots_url = f"{origin}/robots.txt"
        try:
            response = requests.get(robots_url, headers={"User-Agent": user_agent}, timeout=10)
            response.raise_for_status()
            parser = RobotFileParser()
            parser.parse(response.text.splitlines())
            cache[origin] = (parser, robots_url, "")
        except requests.RequestException as exc:
            cache[origin] = (None, robots_url, str(exc))
    parser, robots_url, error = cache[origin]
    if parser is None:
        return False, robots_url, f"Could not verify robots.txt: {error}"
    return parser.can_fetch(user_agent, url), robots_url, ""


def render_html(url, session, use_browser):
    last_error = None
    for attempt in range(RETRIES + 1):
        try:
            response = session.get(url, timeout=TIMEOUT)
            response.raise_for_status()
            ctype = response.headers.get("Content-Type", "").lower()
            if "text/html" not in ctype:
                raise ValueError(f"Expected HTML; server returned {ctype or 'unknown content type'}")
            return response.text, "requests"
        except requests.HTTPError:
            # Do not retry denied, missing, or rate-limited pages in a browser.
            raise
        except requests.RequestException as exc:
            last_error = exc
            if attempt < RETRIES:
                time.sleep(1.5 * (attempt + 1))
    if use_browser:
        try:
            from playwright.sync_api import sync_playwright
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                page = browser.new_page(user_agent=USER_AGENT)
                page.goto(url, wait_until="domcontentloaded", timeout=45000)
                page.wait_for_timeout(1200)
                html = page.content()
                browser.close()
                return html, "playwright"
        except Exception as exc:
            raise RuntimeError(
                f"HTTP fetch failed ({last_error}); browser fallback unavailable/failed ({exc}). "
                "Install Playwright and Chromium with: pip install playwright && playwright install chromium"
            ) from exc
    raise last_error


def field_has_value(label, value):
    if value is None:
        return False
    if label in {"Photo count", "Video available"}:
        return True
    return str(value).strip() != ""


def extract_one(url, config, session, robots_cache, delay, use_browser):
    allowed, robots_url, robots_error = robots_allowed(url, USER_AGENT, robots_cache)
    if not allowed:
        return {
            "Source URL": url, "Fetched at (UTC)": now_utc(),
            "Fetch method": "", "Extraction status": "Skipped - robots policy",
            "Diagnostic": robots_error or f"robots.txt disallows this URL ({robots_url})",
        }
    html, method = render_html(url, session, use_browser)
    soup = BeautifulSoup(html, "html.parser")
    values = extract_page(soup, config)
    populated = sum(field_has_value(label, value) for label, value in values.items())
    total = len(values)
    if populated == total:
        status = "OK"
    elif populated:
        status = "Partial"
    else:
        status = "No listing data extracted"
    row = {
        "Source URL": url, "Fetched at (UTC)": now_utc(),
        "Fetch method": method, "Extraction status": status,
        "Fields populated": f"{populated}/{total}",
        "Diagnostic": "" if populated else "Page fetched, but no supported business/organisation fields matched. Check selectors, page structure, or browser rendering.",
    }
    row.update(values)
    for label, value in values.items():
        row[f"{label} - extracted"] = value not in ("", None, 0, False)
    time.sleep(delay)
    return row


def read_urls(uploaded, pasted):
    urls = []
    if uploaded is not None:
        name = uploaded.name.lower()
        if name.endswith(".csv"):
            frame = pd.read_csv(uploaded)
        else:
            frame = pd.read_excel(uploaded)
        column = next((c for c in frame.columns if str(c).strip().lower() in {"url", "website", "link"}), None)
        if column is None:
            raise ValueError("Input file must contain a URL, Website, or Link column.")
        urls.extend(frame[column].dropna().astype(str).tolist())
    urls.extend(line.strip() for line in pasted.splitlines() if line.strip())
    cleaned = []
    for value in urls:
        value = value.strip()
        if value and value not in cleaned:
            cleaned.append(value)
    return cleaned


def export_excel(frame):
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        frame.to_excel(writer, index=False, sheet_name="Business listings")
        ws = writer.sheets["Business listings"]
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
        for column in ws.columns:
            width = min(max(len(str(cell.value or "")) for cell in column) + 2, 55)
            ws.column_dimensions[column[0].column_letter].width = max(width, 12)
    buffer.seek(0)
    return buffer.getvalue()


st.set_page_config(page_title="Business Directory Metadata Extractor", page_icon="📋", layout="wide")
st.title("Business Directory Metadata Extractor")
st.caption(f"Version {APP_VERSION} · Public business/organisation metadata · Maximum {MAX_URLS} URLs per run")

configs = load_configs()
if not configs:
    st.error("No valid configuration found. Add a JSON file under configs/ with a domain.")
    st.stop()

site = st.selectbox("Website configuration", list(configs))
config = configs[site]
domain = normalize_domain(config.get("domain"))
domain_input = st.text_input("Website domain for this run", value=domain, help="Enter the exact hostname, for example directory.example. The URLs submitted below must belong to this host.")
domain = normalize_domain(domain_input)
st.write("Active domain:", domain)
st.info(
    "This tool is intended for public business and organisation directory pages. "
    "It does not collect individual personal-profile contact numbers, personal demographics, "
    "intimate details, or profile-level service descriptions. It does not log in, bypass CAPTCHAs, "
    "paywalls, access controls, or robots.txt restrictions. A telephone number is included only "
    "when the page clearly identifies it as a business/office/company contact."
)

with st.expander("Supported output fields", expanded=False):
    st.write(", ".join(FIELDS.values()))

uploaded = st.file_uploader("Upload CSV or Excel with a URL column", type=["csv", "xlsx"])
pasted = st.text_area("Or paste URLs (one per line)", height=130)
delay = st.slider("Delay between pages (seconds)", min_value=2, max_value=20, value=5)
use_browser = st.checkbox("Enable optional JavaScript rendering fallback (Playwright)", value=False)
run = st.button("Start extraction", type="primary")

if run:
    try:
        urls = read_urls(uploaded, pasted)
    except Exception as exc:
        st.error(f"Could not read input: {exc}")
        st.stop()
    if not urls:
        st.error("Add at least one URL.")
        st.stop()
    if len(urls) > MAX_URLS:
        st.error(f"Maximum {MAX_URLS} URLs per run. Your input contains {len(urls)} unique URLs.")
        st.stop()
    invalid = [u for u in urls if urlparse(u).scheme not in {"http", "https"} or host_for(u) != domain]
    if invalid:
        st.error(f"{len(invalid)} URL(s) do not match the configured domain ({domain}). Correct the URLs or select the right configuration.")
        st.stop()

    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml"})
    robots_cache = {}
    rows = []
    progress = st.progress(0)
    status_line = st.empty()
    for i, url in enumerate(urls, start=1):
        status_line.write(f"Processing {i}/{len(urls)} · {url}")
        try:
            rows.append(extract_one(url, config, session, robots_cache, delay, use_browser))
        except Exception as exc:
            rows.append({
                "Source URL": url, "Fetched at (UTC)": now_utc(),
                "Fetch method": "", "Extraction status": "Fetch/extraction error",
                "Fields populated": "0/0",
                "Diagnostic": f"{type(exc).__name__}: {exc}",
            })
        progress.progress(i / len(urls))

    output = pd.DataFrame(rows)
    status_counts = output["Extraction status"].value_counts().to_dict()
    populated_cols = [c for c in FIELDS.values() if c in output.columns]
    summary = pd.DataFrame({
        "Field": populated_cols,
        "Records populated": [int(output[c].apply(lambda v: field_has_value(c, v) and not pd.isna(v)).sum()) for c in populated_cols],
        "Records empty": [int(output[c].apply(lambda v: not field_has_value(c, v) or pd.isna(v)).sum()) for c in populated_cols],
    })
    st.subheader("Extraction results")
    a, b, c = st.columns(3)
    a.metric("URLs processed", len(output))
    b.metric("Records with data", int((output["Extraction status"].isin(["OK", "Partial"])).sum()))
    c.metric("No data / errors", int((~output["Extraction status"].isin(["OK", "Partial"])).sum()))
    st.write("Status breakdown:", status_counts)
    st.dataframe(output, use_container_width=True)
    st.subheader("Field-by-field report")
    st.dataframe(summary, use_container_width=True)

    safe_site = re.sub(r"[^a-zA-Z0-9_-]+", "_", site)
    st.download_button("Download Excel workbook", data=export_excel(output),
                       file_name=f"{safe_site}_business_metadata.xlsx",
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    st.download_button("Download CSV", data=output.to_csv(index=False).encode("utf-8-sig"),
                       file_name=f"{safe_site}_business_metadata.csv", mime="text/csv")
    st.download_button("Download field report CSV", data=summary.to_csv(index=False).encode("utf-8-sig"),
                       file_name=f"{safe_site}_field_report.csv", mime="text/csv")
