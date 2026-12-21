import hashlib
import io
import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin, urlparse, urldefrag
from urllib.robotparser import RobotFileParser

import pandas as pd
import requests
import streamlit as st
try:
    from playwright.sync_api import sync_playwright
    PLAYWRIGHT_AVAILABLE = True
except ImportError:
    sync_playwright = None
    PLAYWRIGHT_AVAILABLE = False
from bs4 import BeautifulSoup
from openpyxl.drawing.image import Image as XLImage
from openpyxl.utils import get_column_letter
from PIL import Image as PILImage
from scraper_extractors import extract_age, extract_labeled_value, photo_urls, structured_profile_data, _string_value, clean_location_value, extract_location_value, normalize_country_value, normalize_review_count, transfer_browser_cookies

# OCR is optional: if the system Tesseract executable is not installed, images
# are left untouched rather than being blurred, cropped, or aggressively edited.
try:
    import cv2
    import numpy as np
    import pytesseract
    WATERMARK_OCR_AVAILABLE = True
except ImportError:
    cv2 = None
    np = None
    pytesseract = None
    WATERMARK_OCR_AVAILABLE = False
import phonenumbers
from phonenumbers import PhoneNumberType

APP_DIR = Path(__file__).parent
CONFIG_DIR = APP_DIR / "configs"
CONFIG_DIR.mkdir(exist_ok=True)
APP_VERSION = "4.9"
USER_AGENT = "ConsentBasedDirectoryResearchBot/4.0"
MAX_PROFILES = 200
MAX_DIRECTORY_PAGES = 60
TIMEOUT = (10, 25)
DELAY_DEFAULT = 3

DEFAULT_FIELDS = {
    "display_name": ["h1", "[itemprop='name']", ".profile-name", ".listing-name", ".name"],
    "age": ["[itemprop='age']", "[data-age]", ".profile-age", ".age", "[class*='age']", "meta[property='profile:age']"],
    "badges": [".badge", ".listing-badge", ".profile-badge", "[class*='badge']", "[class*='verified']"],
    "category": ["[itemprop='category']", ".category", ".profile-category", ".listing-category"],
    "neighbourhood": [".neighbourhood", ".neighborhood", ".sub-location", ".profile-area", ".profile-location", ".listing-location", ".escort-location", ".location-name", "[itemprop='addressLocality']"],
    "estate_area": [".estate", ".area", ".estate-name", ".listing-area", ".profile-estate", ".area-name"],
    "city_county": [".city", ".town", ".county", "[itemprop='addressRegion']"],
    "country": [".country", "[itemprop='addressCountry']"],
    "availability": [".availability", ".status", ".available", ".working-hours"],
    "languages": [".languages", ".language-list", "[itemprop='knowsLanguage']"],
    "services": [".services", ".service-list", "[itemprop='makesOffer']"],
    "phone": ["a[href^='tel:']", "[itemprop='telephone']", ".phone", ".contact-phone"],
    "rating": ["[itemprop='ratingValue']", ".rating", ".rating-value"],
    "review_count": ["[itemprop='reviewCount']", "[itemprop='ratingCount']", ".review-count"],
    "photos": [".profile-gallery img", ".listing-gallery img", ".profile-photos img", ".escort-gallery img", ".gallery img", ".profile-photo img", ".profile-image img", "img.profile-photo", "img.profile-image", "[itemprop='image']"],
    "video_available": ["video", "iframe[src*='youtube']", "iframe[src*='vimeo']"],
}
FIELD_LABELS = {
    "display_name": "Name",
    "age": "Age",
    "badges": "Listing badges",
    "category": "Category",
    "neighbourhood": "Sub-location",
    "estate_area": "Estate / area",
    "city_county": "City / town / county",
    "country": "Country",
    "availability": "Availability",
    "languages": "Languages",
    "services": "Services",
    "phone": "Phone number",
    "rating": "Public rating",
    "review_count": "Review count",
}
PROFILE_COLUMNS = [
    "Source URL", "Fetched at (UTC)", "Extraction status", "Name", "Age",
    "Listing badges", "Category", "Sub-location",
    "Estate / area", "City / town / county", "Country",
    "Availability", "Languages", "Services",
    "Phone number", "Public rating", "Review count", "Photo count",
    "Video available (yes/no)", "Photos", "Photo URLs",
]
PHOTO_SELECTORS = [".profile-gallery img", ".listing-gallery img", ".profile-photos img", ".escort-gallery img", ".gallery img", ".profile-photo img", ".profile-image img", "img.profile-photo", "img.profile-image", "[itemprop='image']"]
MAX_PHOTOS_PER_PROFILE = None  # No per-profile cap; workbook byte budget remains the safety limit.
MAX_IMAGE_BYTES = 15 * 1024 * 1024
MAX_WORKBOOK_IMAGE_BYTES = 100 * 1024 * 1024
DEFAULT_CONFIG = {
    "domain": "example.com",
    "profile_url_pattern": "",
    "profile_link_selectors": ["a[href]"],
    "directory_link_selectors": ["a[href]"],
    "fields": DEFAULT_FIELDS,
    "phone_region": "KE",
    "remove_owned_watermarks": False,
    "owned_watermark_terms": ["nairobispot.com", "nairobisport.com"],
}


def now_utc():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def normalize_domain(value):
    value = str(value or "").strip().lower()
    if "://" in value:
        value = urlparse(value).hostname or ""
    return value.split("/")[0].split(":")[0].rstrip(".")


def host_for(url):
    return (urlparse(url).hostname or "").lower().rstrip(".")


def load_configs():
    configs = {}
    for path in sorted(CONFIG_DIR.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and normalize_domain(data.get("domain")):
                configs[path.stem] = data
        except (OSError, json.JSONDecodeError):
            pass
    return configs


def save_config(name, config):
    safe = re.sub(r"[^a-zA-Z0-9_-]+", "_", name.strip()).strip("_")
    if not safe:
        raise ValueError("Enter a configuration name.")
    (CONFIG_DIR / f"{safe}.json").write_text(json.dumps(config, indent=2, ensure_ascii=False), encoding="utf-8")
    return safe


def selectors(value):
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, list):
        return [str(x).strip() for x in value if str(x).strip()]
    return []


def node_value(node):
    if node is None:
        return ""
    if node.name == "meta":
        return node.get("content", "").strip()
    if node.name in {"img", "source"}:
        return node.get("alt", "").strip() or node.get("title", "").strip()
    if node.name == "a" and (node.get("href") or "").lower().startswith("tel:"):
        return node.get("href")[4:].strip()
    return node.get("content") or node.get("datetime") or node.get_text(" ", strip=True)


def select_values(soup, selector_list):
    found = []
    for selector in selectors(selector_list):
        try:
            nodes = soup.select(selector)
        except Exception:
            continue
        for node in nodes:
            value = node_value(node)
            value = re.sub(r"\s+", " ", str(value or "")).strip()
            if value and value not in found:
                found.append(value)
        if found:
            break
    return found


def _phone_region(country_value, fallback_region="KE"):
    value = str(country_value or "").strip().lower()
    aliases = {
        "kenya": "KE", "tanzania": "TZ", "uganda": "UG", "rwanda": "RW",
        "burundi": "BI", "south sudan": "SS", "nigeria": "NG", "ghana": "GH",
        "south africa": "ZA", "united kingdom": "GB", "uk": "GB",
        "united states": "US", "usa": "US", "india": "IN",
        "united arab emirates": "AE", "uae": "AE",
    }
    if len(value) == 2 and value.isalpha():
        return value.upper()
    return aliases.get(value, str(fallback_region or "").strip().upper() or None)


def extract_one_mobile_phone(soup, configured_selectors, country_value, fallback_region="KE"):
    """Return one verified mobile number from explicit public contact fields only."""
    region = _phone_region(country_value, fallback_region)
    values = []
    for selector in selectors(configured_selectors):
        try:
            nodes = soup.select(selector)
        except Exception:
            continue
        for node in nodes:
            raw = node.get("href", "") if node.name == "a" else ""
            value = raw[4:] if raw.lower().startswith("tel:") else node_value(node)
            value = re.sub(r"\s+", " ", str(value or "")).strip()
            if value and value not in values:
                values.append(value)

    # Structured data and explicit label/value layouts are common alternatives
    # to tel: links and CSS phone classes across otherwise unrelated websites.
    structured_phone = _string_value(structured_profile_data(soup).get("telephone"))
    labelled_phone = extract_labeled_value(soup, "phone")
    for extra in (structured_phone, labelled_phone):
        if extra and extra not in values:
            values.append(extra)

    for value in values:
        try:
            for match in phonenumbers.PhoneNumberMatcher(value, region):
                number = match.number
                if not phonenumbers.is_valid_number(number):
                    continue
                # Exclude landlines and ambiguous fixed-line/mobile ranges.
                if phonenumbers.number_type(number) != PhoneNumberType.MOBILE:
                    continue
                return phonenumbers.format_number(number, phonenumbers.PhoneNumberFormat.E164)
        except (phonenumbers.NumberParseException, ValueError):
            continue
    return ""


def _text_values(soup, selector_list):
    values = select_values(soup, selector_list)
    return "; ".join(values)


def _photo_urls(soup, page_url, configured_selectors):
    # Only profile/gallery image elements are eligible. Generic Open Graph images
    # and page-wide social thumbnails are intentionally excluded.
    return photo_urls(soup, page_url, configured_selectors, PHOTO_SELECTORS)



def remove_owned_watermark(image_bytes, watermark_terms, enabled=True):
    """Conservatively inpaint only OCR-detected, explicitly configured owned watermark text.

    The source bytes are never modified. If OCR is unavailable, detection is weak,
    or a detected region is unusually large, the original image is returned.
    """
    if not enabled or not WATERMARK_OCR_AVAILABLE or not watermark_terms:
        return image_bytes, "unchanged"
    try:
        with PILImage.open(io.BytesIO(image_bytes)) as source:
            source.load()
            rgb = source.convert("RGB")
        width, height = rgb.size
        if width < 160 or height < 120:
            return image_bytes, "unchanged - image too small"
        image = cv2.cvtColor(np.array(rgb), cv2.COLOR_RGB2BGR)
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        # Upscale modestly to improve recognition of small corner marks.
        scale = 2 if max(width, height) < 1800 else 1
        work = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC) if scale > 1 else gray
        data = pytesseract.image_to_data(
            work, config="--oem 3 --psm 11",
            output_type=pytesseract.Output.DICT
        )
        terms = [re.sub(r"[^a-z0-9]", "", str(term).lower()) for term in watermark_terms if str(term).strip()]
        terms = [term for term in terms if len(term) >= 5]
        if not terms:
            return image_bytes, "unchanged - no valid watermark terms"
        mask = np.zeros((height, width), dtype=np.uint8)
        # OCR often splits a domain into separate words (e.g. "nairobispot" + ".com").
        # Join words from the same OCR line before matching the configured phrase.
        lines = {}
        for i, raw_text in enumerate(data.get("text", [])):
            word = str(raw_text or "").strip()
            if not word:
                continue
            try:
                confidence = float(data["conf"][i])
            except (ValueError, TypeError, KeyError):
                continue
            if confidence < 45:
                continue
            key = (
                data.get("block_num", [0] * len(data["text"]))[i],
                data.get("par_num", [0] * len(data["text"]))[i],
                data.get("line_num", [0] * len(data["text"]))[i],
            )
            x = int(data["left"][i] / scale)
            y = int(data["top"][i] / scale)
            w = max(1, int(data["width"][i] / scale))
            h = max(1, int(data["height"][i] / scale))
            entry = lines.setdefault(key, {"words": [], "x1": x, "y1": y, "x2": x+w, "y2": y+h, "confidence": []})
            entry["words"].append(word)
            entry["x1"] = min(entry["x1"], x)
            entry["y1"] = min(entry["y1"], y)
            entry["x2"] = max(entry["x2"], x+w)
            entry["y2"] = max(entry["y2"], y+h)
            entry["confidence"].append(confidence)
        matched = 0
        for entry in lines.values():
            normalized = re.sub(r"[^a-z0-9]", "", " ".join(entry["words"]).lower())
            average_confidence = sum(entry["confidence"]) / max(len(entry["confidence"]), 1)
            if average_confidence < 62 or not any(term in normalized for term in terms):
                continue
            x, y = entry["x1"], entry["y1"]
            w, h = entry["x2"] - x, entry["y2"] - y
            # A very large box is likely ordinary page text, not a small watermark.
            if w * h > width * height * 0.12:
                continue
            pad = max(2, min(5, int(min(width, height) * 0.003)))
            x1, y1 = max(0, x-pad), max(0, y-pad)
            x2, y2 = min(width, x+w+pad), min(height, y+h+pad)
            mask[y1:y2, x1:x2] = 255
            matched += 1
        if not matched:
            return image_bytes, "unchanged - no confident match"
        # Refuse broad masks: a mistaken OCR match must not damage a large image area.
        if cv2.countNonZero(mask) > width * height * 0.025:
            return image_bytes, "unchanged - detected area too large"
        restored = cv2.inpaint(image, mask, 3, cv2.INPAINT_TELEA)
        output = io.BytesIO()
        PILImage.fromarray(cv2.cvtColor(restored, cv2.COLOR_BGR2RGB)).save(
            output, format="JPEG", quality=94, optimize=True
        )
        return output.getvalue(), f"processed ({matched} detected text region(s))"
    except Exception:
        # Quality-first fallback: never fail a scrape or replace an image with a
        # questionable restoration.
        return image_bytes, "unchanged - processing error"


def download_profile_photos(url, html, config, session, robots_cache, remaining_workbook_bytes=MAX_WORKBOOK_IMAGE_BYTES,
                            remove_watermarks=False, watermark_terms=None, seen_image_hashes=None,
                            diagnostics=None):
    soup = BeautifulSoup(html, "html.parser")
    configured = config.get("fields", {}) if isinstance(config.get("fields"), dict) else {}
    urls = _photo_urls(soup, url, configured.get("photos"))
    downloaded = []
    total_bytes = 0
    workbook_limit = min(MAX_WORKBOOK_IMAGE_BYTES, max(0, int(remaining_workbook_bytes)))

    def report(image_url, result, reason=""):
        if diagnostics is not None:
            diagnostics.append({
                "Profile URL": url,
                "Image URL": image_url,
                "Result": result,
                "Reason": reason,
            })

    if not urls:
        report("", "No source gallery images found", "Neither static HTML nor the supplied HTML contained an eligible gallery image URL. Browser discovery is also run separately.")
        return downloaded, 0

    # Each discovered candidate is attempted; failures are recorded individually.
    if not urls:
        report("", "No gallery candidates", "No configured/fallback gallery image selector matched an image URL.")
        return downloaded, 0

    for image_url in urls:
        if total_bytes >= workbook_limit:
            report(image_url, "Workbook limit reached", "The remaining workbook image-byte allowance is exhausted.")
            break
        allowed, reason = allowed_by_robots(image_url, robots_cache, session)
        if not allowed:
            report(image_url, "Skipped by robots.txt", reason)
            continue
        try:
            response = session.get(
                image_url,
                timeout=TIMEOUT,
                stream=True,
                headers={
                    "Referer": url,
                    "Accept": "image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8",
                },
            )
            response.raise_for_status()
            length = int(response.headers.get("Content-Length") or 0)
            if length > MAX_IMAGE_BYTES:
                report(image_url, "Skipped - file too large", f"Content-Length is {length} bytes; limit is {MAX_IMAGE_BYTES}.")
                continue
            chunks = []
            size = 0
            too_large = False
            for chunk in response.iter_content(64 * 1024):
                if not chunk:
                    continue
                size += len(chunk)
                if size > MAX_IMAGE_BYTES or total_bytes + size > workbook_limit:
                    too_large = True
                    break
                chunks.append(chunk)
            if too_large:
                report(image_url, "Skipped - download exceeds size limit", f"Downloaded size exceeded the per-image or workbook limit ({MAX_IMAGE_BYTES} bytes per image).")
                continue
            if not chunks:
                report(image_url, "Skipped - empty response", "The image server returned no body.")
                continue
            data = b"".join(chunks)
            try:
                with PILImage.open(io.BytesIO(data)) as im:
                    im.seek(0)
                    if im.width < 100 or im.height < 100:
                        report(image_url, "Skipped - image too small", f"Actual image dimensions are {im.width}x{im.height}; minimum is 100x100.")
                        continue
                    normalized = im.convert("RGB")
                    image_buffer = io.BytesIO()
                    normalized.save(image_buffer, format="JPEG", quality=92, optimize=True)
                    data = image_buffer.getvalue()
            except (OSError, ValueError) as exc:
                report(image_url, "Skipped - not a readable image", str(exc)[:240])
                continue

            digest = hashlib.sha256(data).hexdigest()
            if seen_image_hashes is not None and digest in seen_image_hashes:
                report(image_url, "Skipped - duplicate within profile", "The same image bytes were already collected for this profile.")
                continue
            data, watermark_status = remove_owned_watermark(
                data, watermark_terms or [], enabled=remove_watermarks
            )
            if len(data) > MAX_IMAGE_BYTES or total_bytes + len(data) > workbook_limit:
                report(image_url, "Skipped - processed image exceeds size limit")
                continue
            if seen_image_hashes is not None:
                seen_image_hashes.add(digest)
            downloaded.append({
                "Source URL": url,
                "Image URL": image_url,
                "Photo number": len(downloaded) + 1,
                "Image bytes": data,
                "Watermark processing": watermark_status,
            })
            total_bytes += len(data)
            report(image_url, "Downloaded", f"{len(data)} bytes embedded.")
        except requests.RequestException as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            reason_text = f"HTTP {status}: {exc}" if status else str(exc)
            report(image_url, "Download failed", reason_text[:300])
        except (OSError, ValueError) as exc:
            report(image_url, "Download failed", str(exc)[:300])

    return downloaded, len(downloaded)

def extract_profile(url, html, config, fetch_method, photo_count, fallback_age=""):
    soup = BeautifulSoup(html, "html.parser")
    configured = config.get("fields", {}) if isinstance(config.get("fields"), dict) else {}
    structured = structured_profile_data(soup)
    result = {column: "" for column in PROFILE_COLUMNS}
    result["Source URL"] = url
    result["Fetched at (UTC)"] = now_utc()
    values_found = 0
    structured_keys = {
        "display_name": "name", "age": "age", "neighbourhood": "neighbourhood",
        "estate_area": "estate_area", "city_county": "city_county", "country": "country",
        "category": "category", "availability": "availability", "languages": "knowsLanguage",
        "services": "services", "rating": "rating", "review_count": "reviewCount",
    }
    for key, label in FIELD_LABELS.items():
        if key == "display_name" and host_for(url).removeprefix("www.") == "nairobiraha.co.ke":
            # Nairobi Raha profile pages expose the authoritative name as a
            # visible "Name:" field. Prefer it over site-wide SEO headings.
            vals = extract_nairobiraha_profile_name(soup, structured)
        elif key == "age":
            vals = extract_age(soup, configured.get(key) or DEFAULT_FIELDS[key]) or str(fallback_age or "")
        elif key == "phone":
            vals = extract_one_mobile_phone(
                soup, configured.get(key) or DEFAULT_FIELDS[key],
                _text_values(soup, configured.get("country") or DEFAULT_FIELDS["country"]),
                config.get("phone_region", "KE"),
            )
        elif key in {"neighbourhood", "estate_area"}:
            vals = extract_location_value(soup, configured.get(key) or DEFAULT_FIELDS[key])
        else:
            vals = _text_values(soup, configured.get(key) or DEFAULT_FIELDS[key])
            if not vals:
                structured_value = structured.get(structured_keys.get(key, key))
                vals = _string_value(structured_value)
            if not vals:
                vals = extract_labeled_value(soup, key)
        if key in {"neighbourhood", "estate_area"}:
            vals = clean_location_value(vals)
            if not vals:
                structured_value = structured.get(structured_keys.get(key, key))
                vals = clean_location_value(_string_value(structured_value))
            if not vals:
                vals = clean_location_value(extract_labeled_value(soup, key))
        elif key == "country":
            vals = normalize_country_value(vals) or normalize_country_value(
                _string_value(structured.get(structured_keys.get(key, key)))
            )
        elif key == "review_count":
            # Never export review prompts, login notices or "No reviews yet".
            # Keep only a real numeric count, preferring structured data if present.
            vals = normalize_review_count(vals) or normalize_review_count(
                _string_value(structured.get(structured_keys.get(key, key)))
            )
        result[label] = vals
        if vals:
            values_found += 1

    result["Photo count"] = photo_count
    result["Video available (yes/no)"] = "Yes" if any(
        soup.select_one(selector) for selector in ["video", "iframe[src*='youtube']", "iframe[src*='vimeo']"]
    ) else "No"
    if values_found >= 8:
        result["Extraction status"] = "OK"
    elif values_found:
        result["Extraction status"] = "Partial"
    else:
        result["Extraction status"] = "No profile data"
    return result

def robots_parser_for(url, cache, session):
    parsed = urlparse(url)
    origin = f"{parsed.scheme}://{parsed.netloc}"
    if origin not in cache:
        robots_url = f"{origin}/robots.txt"
        try:
            response = session.get(robots_url, timeout=10)
            parser = RobotFileParser()
            parser.set_url(robots_url)
            if response.status_code == 404:
                # No robots.txt file means there are no published crawl rules.
                parser.parse([])
            else:
                response.raise_for_status()
                parser.parse(response.text.splitlines())
            cache[origin] = parser
        except requests.RequestException as exc:
            cache[origin] = str(exc)
    return cache[origin]


def allowed_by_robots(url, cache, session):
    parser = robots_parser_for(url, cache, session)
    if isinstance(parser, str):
        return False, f"Could not verify robots.txt: {parser}"
    return parser.can_fetch(USER_AGENT, url), "Disallowed by robots.txt"


def fetch_html(url, session, use_browser=False):
    if use_browser:
        if not PLAYWRIGHT_AVAILABLE:
            raise RuntimeError(
                "JavaScript photo fallback requires Playwright. Run "
                "'pip install -r requirements.txt' and 'playwright install chromium'."
            )
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            try:
                context = browser.new_context(
                    user_agent=USER_AGENT,
                    viewport={"width": 1440, "height": 1200},
                )
                page = context.new_page()
                # Allow the browser to load gallery images normally. Some gallery
                # scripts only create/populate their slides after image load events.
                # The scraper still downloads the final image bytes separately via
                # requests, where robots.txt and size checks are enforced.
                page.goto(url, wait_until="domcontentloaded", timeout=45000)
                page.wait_for_timeout(1200)
                # Trigger scroll-based lazy loading so gallery src/data-src values
                # are populated before the DOM is inspected.
                page.evaluate("""async () => {
                    const step = Math.max(500, Math.floor(window.innerHeight * 0.8));
                    for (let y = 0; y < document.body.scrollHeight; y += step) {
                        window.scrollTo(0, y);
                        await new Promise(resolve => setTimeout(resolve, 180));
                    }
                    window.scrollTo(0, 0);
                }""")
                page.wait_for_timeout(1500)
                # The browser may have obtained CDN/session cookies while loading the
                # gallery. Reuse those cookies for the requests-based image downloader;
                # otherwise a gallery visible in Chromium can still return 401/403 when
                # the same image URL is fetched by requests.
                transfer_browser_cookies(context.cookies(), session.cookies)
                # currentSrc is the browser's resolved URL after responsive-image
                # selection and lazy loading. Persist it into the DOM so BeautifulSoup
                # can discover it even when the original src is a placeholder.
                page.evaluate("""() => {
                    for (const image of document.querySelectorAll('img, source')) {
                        const current = image.currentSrc || image.src || '';
                        if (current && !current.startsWith('data:')) {
                            image.setAttribute('data-browser-current-src', current);
                        }
                    }
                    // Capture CSS background galleries after scripts and lazy loading.
                    for (const node of document.querySelectorAll(
                        '[class*="gallery"], [id*="gallery"], [class*="photo"], ' +
                        '[id*="photo"], [class*="slider"], [data-gallery]'
                    )) {
                        const background = getComputedStyle(node).backgroundImage || '';
                        const match = background.match(/url\\(["']?(.*?)["']?\\)/i);
                        if (match && match[1] && !match[1].startsWith('data:')) {
                            node.setAttribute('data-browser-background', match[1]);
                        }
                    }
                }""")
                return page.content(), "playwright"
            finally:
                browser.close()

    response = session.get(url, timeout=TIMEOUT)
    response.raise_for_status()
    content_type = response.headers.get("Content-Type", "").lower()
    if "text/html" not in content_type:
        raise ValueError(f"Not an HTML page ({content_type or 'unknown content type'})")
    return response.text, "requests"


def normalize_link(href, base, domain):
    if not href:
        return ""
    url = urldefrag(urljoin(base, href))[0]
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or host_for(url) != domain:
        return ""
    if parsed.path.lower().endswith((".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".pdf", ".zip", ".mp4", ".webm", ".css", ".js", ".xml", ".json", ".woff", ".woff2", ".ttf", ".ico")):
        return ""
    return url.rstrip("/") + ("/" if parsed.path.endswith("/") else "")


def _path_parts(url):
    return [part for part in urlparse(url).path.split("/") if part]


def _is_utility_path(path):
    blocked = {
        "login", "logout", "register", "signup", "sign-in", "account", "admin",
        "contact", "about", "privacy", "terms", "policy", "help", "faq",
        "cart", "checkout", "wp-admin", "feed", "tag", "author",
    }
    return any(part.lower() in blocked for part in _path_parts("https://local" + path))


def _anchor_context(node):
    bits = [
        node.get_text(" ", strip=True),
        str(node.get("class", "")),
        str(node.get("id", "")),
        str(node.get("title", "")),
        str(node.get("aria-label", "")),
    ]
    parent = node
    for _ in range(3):
        parent = parent.parent
        if not getattr(parent, "attrs", None):
            break
        bits.extend([str(parent.get("class", "")), str(parent.get("id", ""))])
    return " ".join(bits).lower()


def _looks_like_profile_link(node, url, profile_pattern):
    path = urlparse(url).path
    parts = _path_parts(url)
    if not parts or _is_utility_path(path):
        return False, False

    pattern_match = bool(profile_pattern and profile_pattern.search(path))
    context = _anchor_context(node)
    card_hint = bool(re.search(
        r"profile|listing|escort|member|provider|business|person|result|item-card",
        context,
    ))

    # Explicit singular profile route segments commonly introduce a detail page:
    # /escort/name/, /profile/name/, /listing/name/, /member/name/.
    singular_route = {"escort", "each-escort", "profile", "listing", "provider", "member", "business"}
    explicit_route = any(part.lower() in singular_route for part in parts[:-1])

    # Nested directory URLs often include a numeric record ID immediately before
    # the final slug, e.g. /region/city/area/65/name/. This is a strong detail-page
    # signal; URL depth alone is NOT, because deep URLs often represent categories.
    numeric_detail = (
        len(parts) >= 2
        and parts[-2].isdigit()
        and parts[-1].lower() not in {
            "page", "category", "directory", "browse", "search", "profiles",
            "listings", "escorts", "members", "providers", "businesses",
        }
    )

    generic_leaf = parts[-1].lower() in {
        "page", "pages", "category", "categories", "directory", "browse",
        "search", "profiles", "listings", "escorts", "members", "providers",
        "businesses", "locations", "region", "city", "areas",
    }
    heuristic_match = (card_hint or explicit_route or numeric_detail) and not generic_leaf
    return pattern_match or heuristic_match, pattern_match


def discover_urls(start_url, config, session, robots_cache, max_profiles, max_pages, delay, progress_callback=None, profile_metadata=None):
    domain = host_for(start_url)
    pattern_text = str(config.get("profile_url_pattern") or "").strip()
    profile_pattern = None
    if pattern_text:
        try:
            profile_pattern = re.compile(pattern_text, re.I)
        except re.error as exc:
            raise ValueError(f"Invalid profile URL pattern: {exc}") from exc

    configured_selectors = selectors(config.get("directory_link_selectors")) or ["a[href]"]
    queue = [(start_url, 0)]
    queued = {start_url}
    attempted = set()
    fetched = set()
    discovered = []
    discovered_set = set()
    diagnostics = []
    stats = {
        "pages_attempted": 0, "pages_fetched": 0, "links_examined": 0,
        "pattern_matches": 0, "heuristic_matches": 0, "pages_skipped": 0,
    }

    while queue and len(fetched) < max_pages and len(discovered) < max_profiles:
        page_url, depth = queue.pop(0)
        if page_url in attempted or depth > 5:
            continue
        attempted.add(page_url)
        stats["pages_attempted"] += 1

        allowed, reason = allowed_by_robots(page_url, robots_cache, session)
        if not allowed:
            stats["pages_skipped"] += 1
            diagnostics.append({"URL": page_url, "Result": "Skipped", "Reason": reason})
            continue
        try:
            html, _ = fetch_html(page_url, session, False)
            soup = BeautifulSoup(html, "html.parser")
            fetched.add(page_url)
            stats["pages_fetched"] += 1
        except Exception as exc:
            diagnostics.append({"URL": page_url, "Result": "Fetch error", "Reason": str(exc)})
            continue

        # Always inspect normal anchors, plus site-specific selector results.
        nodes = list(soup.select("a[href]"))
        for selector in configured_selectors:
            try:
                nodes.extend(soup.select(selector))
            except Exception:
                continue
        unique_nodes, seen_nodes = [], set()
        for node in nodes:
            if node.get("href") and id(node) not in seen_nodes:
                seen_nodes.add(id(node))
                unique_nodes.append(node)

        extra_links = [(node, node.get("href")) for node in soup.select("link[rel~='next'][href]")]
        extra_links.extend((node, node.get("href")) for node in unique_nodes)
        follow_links = []

        for node, href in extra_links:
            stats["links_examined"] += 1
            link = normalize_link(href, page_url, domain)
            if not link or link == page_url:
                continue

            is_candidate, pattern_match = _looks_like_profile_link(node, link, profile_pattern)
            if is_candidate and link not in discovered_set and link not in fetched and link not in attempted:
                discovered_set.add(link)
                discovered.append(link)
                if profile_metadata is not None:
                    # Keep age visible on the directory card as a fallback when
                    # the individual detail page omits a dedicated age field.
                    card = node
                    for _ in range(3):
                        parent = getattr(card, "parent", None)
                        if parent is None or not getattr(parent, "attrs", None):
                            break
                        card = parent
                    card_age = extract_age(card, DEFAULT_FIELDS["age"])
                    if card_age:
                        profile_metadata[link] = {"Age": card_age}
                if pattern_match:
                    stats["pattern_matches"] += 1
                else:
                    stats["heuristic_matches"] += 1
                if len(discovered) >= max_profiles:
                    break

            if is_candidate:
                # Profile URLs are collected for extraction, not consumed from the
                # limited directory-page crawl budget.
                continue
            if link in queued or link in attempted or depth >= 5 or _is_utility_path(urlparse(link).path):
                continue
            label = _anchor_context(node)
            priority = 0 if (
                node.get("rel") == ["next"]
                or re.search(r"\b(next|older|more|page\s*\d+)\b", label)
                or re.search(r"([?&]page=|/page/\d+)", link, re.I)
            ) else (1 if re.search(r"directory|category|browse|profile|listing|escort|provider|member", link, re.I) else 2)
            follow_links.append((priority, link, depth + 1))

        for _, link, next_depth in sorted(follow_links, key=lambda item: item[0]):
            if link not in queued and link not in attempted:
                queued.add(link)
                queue.append((link, next_depth))

        if progress_callback:
            progress_callback(stats, len(discovered), max_pages, max_profiles)
        time.sleep(delay)

    return discovered[:max_profiles], diagnostics, len(fetched), stats


def export_excel(frame, diagnostics, photos):
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        # Profiles is the master dataset; column S contains that profile's primary photo.
        profile_frame = frame.reindex(columns=PROFILE_COLUMNS).copy()
        profile_frame["Photos"] = ""
        profile_frame.to_excel(writer, index=False, sheet_name="Profiles")
        diagnostics.to_excel(writer, index=False, sheet_name="Discovery report")
        primary_by_profile = {}
        for photo in photos:
            primary_by_profile.setdefault(photo["Source URL"], photo)
        # Keep a URL manifest for every downloaded image, including each profile primary image.
        # The workbook continues to embed actual image bytes for admin review.
        photo_rows = [{
            "Source URL": photo["Source URL"],
            "Image URL": photo["Image URL"],
            "Photo number": photo["Photo number"],
            "Photo": "",
        } for photo in photos]
        pd.DataFrame(photo_rows, columns=["Source URL", "Image URL", "Photo number", "Photo"]).to_excel(
            writer, index=False, sheet_name="Photos"
        )

        for ws in writer.book.worksheets:
            ws.freeze_panes = "A2"
            ws.auto_filter.ref = ws.dimensions
            for col in ws.columns:
                width = min(max(len(str(c.value or "")) for c in col) + 2, 55)
                ws.column_dimensions[col[0].column_letter].width = max(width, 12)

        profile_ws = writer.book["Profiles"]
        photo_column_letter = get_column_letter(PROFILE_COLUMNS.index("Photos") + 1)
        photo_url_column_letter = get_column_letter(PROFILE_COLUMNS.index("Photo URLs") + 1)
        profile_ws.column_dimensions[photo_column_letter].width = 24
        profile_ws.column_dimensions[photo_url_column_letter].width = 58
        for row_index, profile in enumerate(profile_frame.to_dict("records"), start=2):
            primary = primary_by_profile.get(profile.get("Source URL"))
            if not primary:
                continue
            try:
                image = XLImage(io.BytesIO(primary["Image bytes"]))
                image.width = 120
                image.height = 90
                profile_ws.add_image(image, f"{photo_column_letter}{row_index}")
                profile_ws.row_dimensions[row_index].height = 72
            except (OSError, ValueError, TypeError):
                profile_ws.cell(row=row_index, column=PROFILE_COLUMNS.index("Photos") + 1, value="Image unavailable")

        photo_ws = writer.book["Photos"]
        photo_ws.column_dimensions["A"].width = 48
        photo_ws.column_dimensions["B"].width = 58
        photo_ws.column_dimensions["C"].width = 14
        photo_ws.column_dimensions["D"].width = 24
        for row_index, photo in enumerate(photos, start=2):
            try:
                image = XLImage(io.BytesIO(photo["Image bytes"]))
                image.width = 150
                image.height = 110
                photo_ws.add_image(image, f"D{row_index}")
                photo_ws.row_dimensions[row_index].height = 86
            except (OSError, ValueError, TypeError):
                photo_ws.cell(row=row_index, column=4, value="Image could not be embedded")
    buffer.seek(0)
    return buffer.getvalue()

st.set_page_config(page_title="Consent-based Website Research Scraper", page_icon="🔎", layout="wide")
st.title("Website Profile Research Scraper")
st.caption(f"Version {APP_VERSION} · Automatic same-site link discovery · Maximum {MAX_PROFILES} profiles per run")
st.caption("JavaScript gallery fallback: " + ("available" if PLAYWRIGHT_AVAILABLE else "not installed — run pip install -r requirements.txt, then playwright install chromium"))

st.warning(
    "Use only on websites and records you own or are explicitly authorised to process, with documented consent where personal information is involved. "
    "You are responsible for complying with applicable privacy law and the site's terms. The scraper does not log in, bypass CAPTCHAs, paywalls, access controls, or robots.txt."
)

# Keep the NairobiSpot workbook uploader visible on every app rerun,
# independently of whether a scraping job has been started or completed.
from nairobispot_import import render_import_centre

render_import_centre()

st.divider()
st.header("Website scraper")

configs = load_configs()
config_names = list(configs)
mode = st.radio("Configuration", ["Use saved website", "Add / edit website"], horizontal=True)
if mode == "Use saved website" and config_names:
    selected = st.selectbox("Saved website", config_names)
    config = configs[selected].copy()
    config_name = selected
else:
    config_name = st.text_input("Configuration name", value="my_website")
    config = DEFAULT_CONFIG.copy()
    config["fields"] = {k: list(v) for k, v in DEFAULT_FIELDS.items()}
    if config_names:
        base_name = st.selectbox("Start from existing configuration (optional)", ["Blank defaults"] + config_names)
        if base_name != "Blank defaults":
            config = configs[base_name].copy()
            config_name = st.text_input("Save as configuration name", value=f"{base_name}_copy")

domain_input = st.text_input("Website domain", value=str(config.get("domain", "")), help="Enter the hostname only, e.g. yourdomain.com")
config["domain"] = normalize_domain(domain_input)
pattern = st.text_input("Optional profile URL pattern (regular expression)", value=str(config.get("profile_url_pattern", "")), help="Optional override. Leave blank to let automatic URL-shape and profile-card detection identify profile pages, including nested URLs.")
config["profile_url_pattern"] = pattern

with st.expander("Discovery and extraction selectors", expanded=False):
    st.caption("Selectors are CSS selectors, one per line. Set these to match your site's profile cards and profile-page fields.")
    dsel = st.text_area("Directory link selectors", value="\n".join(selectors(config.get("directory_link_selectors")) or ["a[href]"]), height=75)
    config["directory_link_selectors"] = [x.strip() for x in dsel.splitlines() if x.strip()]
    for key, label in FIELD_LABELS.items():
        default_value = "\n".join(selectors(config.get("fields", {}).get(key)) or DEFAULT_FIELDS[key])
        edited = st.text_area(f"{label} selectors", value=default_value, height=65, key=f"field_{key}_{config_name}")
        config.setdefault("fields", {})[key] = [x.strip() for x in edited.splitlines() if x.strip()]
    phone_region = st.text_input("Default phone country (ISO code)", value=str(config.get("phone_region", "KE")), max_chars=2, help="Used only when a contact number is local and the profile does not identify its country. Example: KE for Kenya.")
    config["phone_region"] = phone_region.strip().upper()
    photo_defaults = "\n".join(selectors(config.get("fields", {}).get("photos")) or PHOTO_SELECTORS)
    photo_selectors_text = st.text_area("Photo gallery image selectors", value=photo_defaults, height=75, help="Target the listing's own gallery, not avatars, logos or unrelated page images.")
    config.setdefault("fields", {})["photos"] = [x.strip() for x in photo_selectors_text.splitlines() if x.strip()]

st.divider()
st.subheader("Owned watermark processing")
remove_watermarks = st.checkbox(
    "Remove my own watermark from downloaded photos",
    value=bool(config.get("remove_owned_watermarks", False)),
    help="Uses OCR to locate only the watermark text entered below, wherever it appears. Uncertain matches are left untouched."
)
config["remove_owned_watermarks"] = remove_watermarks
watermark_terms_text = st.text_input(
    "My watermark text (comma-separated)",
    value=", ".join(config.get("owned_watermark_terms", ["nairobispot.com", "nairobisport.com"])),
    help="Enter only watermark text that you own or are authorised to remove."
)
config["owned_watermark_terms"] = [term.strip() for term in watermark_terms_text.split(",") if term.strip()]
if remove_watermarks and not WATERMARK_OCR_AVAILABLE:
    st.warning("Watermark removal dependencies are not installed. Images will remain unchanged. Install requirements and the Tesseract OCR system package as described in README.")
elif remove_watermarks:
    st.caption("Quality-first mode: only high-confidence matching text boxes are inpainted. Original downloaded bytes remain unchanged in memory; if detection fails or covers too much area, the image is kept as-is.")

if st.button("Save website configuration"):
    if not config["domain"]:
        st.error("Enter a valid website domain before saving.")
    else:
        try:
            saved_name = save_config(config_name, config)
            st.success(f"Saved configuration: {saved_name}.json")
        except Exception as exc:
            st.error(f"Could not save configuration: {exc}")

st.divider()
start_url = st.text_input("Homepage or directory URL", value=f"https://{config['domain']}/" if config["domain"] else "")
col1, col2, col3 = st.columns(3)
max_profiles = col1.number_input("Maximum profiles", min_value=1, max_value=MAX_PROFILES, value=200, step=10)
max_pages = col2.number_input("Maximum directory pages to explore", min_value=1, max_value=MAX_DIRECTORY_PAGES, value=40, step=5)
delay = col3.slider("Delay between requests (seconds)", min_value=1, max_value=10, value=DELAY_DEFAULT)
confirm_authority = st.checkbox("I confirm I own this website or have written authorisation and the required consent to process the selected profile data.")
run = st.button("Discover and extract profiles", type="primary", disabled=not confirm_authority)

if run:
    parsed = urlparse(start_url.strip())
    if parsed.scheme not in {"http", "https"} or host_for(start_url) != config["domain"]:
        st.error("Enter a valid homepage/directory URL on the configured domain.")
        st.stop()
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml"})
    robots_cache = {}
    discovery_progress = st.progress(0)
    discovery_status = st.empty()

    def update_discovery(stats, found, page_limit, profile_limit):
        # Track discovered profiles so found X/Y reaching its target fills the bar.
        discovery_progress.progress(min(max(found / max(profile_limit, 1), 0.0), 1.0))
        discovery_status.write(
            f"Discovery: fetched {stats['pages_fetched']} pages; examined {stats['links_examined']} links; "
            f"found {found}/{profile_limit} profile URLs."
        )

    profile_metadata = {}
    with st.spinner("Discovering profile pages..."):
        profile_urls, discovery_errors, pages_visited, discovery_stats = discover_urls(
            start_url.strip(), config, session, robots_cache, int(max_profiles),
            int(max_pages), int(delay), update_discovery, profile_metadata
        )

    st.subheader("Discovery results")
    a, b, c = st.columns(3)
    a.metric("Pages successfully fetched", pages_visited)
    b.metric("Unique profile URLs found", len(profile_urls))
    c.metric("Links examined", discovery_stats["links_examined"])
    st.caption(
        f"Attempted: {discovery_stats['pages_attempted']} · "
        f"Pattern matches: {discovery_stats['pattern_matches']} · "
        f"Automatic matches: {discovery_stats['heuristic_matches']} · "
        f"Skipped by robots/access checks: {discovery_stats['pages_skipped']}"
    )
    if profile_urls:
        st.dataframe(pd.DataFrame({"Discovered profile URL": profile_urls}), use_container_width=True)
    else:
        st.error("No profile URLs were discovered. Check whether the site exposes profile links in its HTML, whether robots.txt permits access, and whether the page requires JavaScript or a login.")

    rows = []
    all_photos = []
    photo_diagnostics = []
    total_photo_bytes = 0
    extraction_progress = st.progress(0)
    extraction_status = st.empty()
    for index, url in enumerate(profile_urls, start=1):
        extraction_status.write(f"Extracting profile {index}/{len(profile_urls)}: {url}")
        allowed, reason = allowed_by_robots(url, robots_cache, session)
        if not allowed:
            row = {column: "" for column in PROFILE_COLUMNS}
            row.update({"Source URL": url, "Fetched at (UTC)": now_utc(), "Extraction status": "Skipped - robots policy", "Photo count": 0, "Video available (yes/no)": "No"})
            rows.append(row)
        else:
            try:
                html, method = fetch_html(url, session, False)
                seen_image_hashes = set()
                profile_diagnostics = []
                profile_photos, gallery_photo_count = download_profile_photos(
                    url, html, config, session, robots_cache,
                    MAX_WORKBOOK_IMAGE_BYTES - total_photo_bytes,
                    remove_watermarks=bool(config.get("remove_owned_watermarks", False)),
                    watermark_terms=config.get("owned_watermark_terms", []),
                    # Duplicate detection is scoped to this profile only; identical
                    # photographs on different profiles must not erase either record.
                    seen_image_hashes=seen_image_hashes,
                    diagnostics=profile_diagnostics,
                )

                # Always inspect a rendered page as well: a static page can contain
                # some photos while JavaScript adds further lazy-loaded gallery items.
                if not any(item.get("Result") == "Skipped by robots.txt" for item in profile_diagnostics):
                    try:
                        rendered_html, rendered_method = fetch_html(url, session, True)
                        rendered_candidates = _photo_urls(
                            BeautifulSoup(rendered_html, "html.parser"),
                            url,
                            (config.get("fields", {}) or {}).get("photos"),
                        )
                        if rendered_candidates:
                            # Feed browser-resolved currentSrc/original URLs through the
                            # same validated downloader. Existing images are deduplicated.
                            rendered_gallery = BeautifulSoup("<div class='profile-gallery'></div>", "html.parser")
                            gallery = rendered_gallery.div
                            for image_url in rendered_candidates:
                                image = rendered_gallery.new_tag("img", src=image_url)
                                gallery.append(image)
                            rendered_diagnostics = []
                            rendered_photos, rendered_count = download_profile_photos(
                                url, str(rendered_gallery), config, session, robots_cache,
                                MAX_WORKBOOK_IMAGE_BYTES - total_photo_bytes -
                                sum(len(photo["Image bytes"]) for photo in profile_photos),
                                remove_watermarks=bool(config.get("remove_owned_watermarks", False)),
                                watermark_terms=config.get("owned_watermark_terms", []),
                                seen_image_hashes=seen_image_hashes,
                                diagnostics=rendered_diagnostics,
                            )
                            profile_diagnostics.extend(rendered_diagnostics)
                            profile_photos.extend(rendered_photos)
                            gallery_photo_count = len(profile_photos)
                            html, method = rendered_html, rendered_method
                        else:
                            profile_diagnostics.append({
                                "Profile URL": url, "Image URL": "",
                                "Result": "No gallery candidates after JavaScript render",
                                "Reason": "Browser rendering completed, but no accessible profile/gallery image URLs were found.",
                            })
                    except Exception as browser_exc:
                        profile_diagnostics.append({
                            "Profile URL": url, "Image URL": "",
                            "Result": "Browser discovery failed",
                            "Reason": str(browser_exc)[:300],
                        })

                photo_diagnostics.extend(profile_diagnostics)
                all_photos.extend(profile_photos)
                total_photo_bytes += sum(len(photo["Image bytes"]) for photo in profile_photos)
                profile_row = extract_profile(
                    url, html, config, method, gallery_photo_count,
                    fallback_age=profile_metadata.get(url, {}).get("Age", ""),
                )
                profile_row["Photo URLs"] = "; ".join(photo["Image URL"] for photo in profile_photos)
                rows.append(profile_row)
            except Exception as exc:
                photo_diagnostics.append({
                    "Profile URL": url, "Image URL": "",
                    "Result": "Profile scraper failure",
                    "Reason": str(exc)[:300],
                })
                row = {column: "" for column in PROFILE_COLUMNS}
                row.update({"Source URL": url, "Fetched at (UTC)": now_utc(), "Extraction status": "Fetch error", "Photo count": 0, "Video available (yes/no)": "No"})
                rows.append(row)
        extraction_progress.progress(index / max(len(profile_urls), 1))
        time.sleep(delay)

    output = pd.DataFrame(rows, columns=PROFILE_COLUMNS)
    diagnostics = pd.DataFrame(discovery_errors, columns=["URL", "Result", "Reason"])
    st.subheader("Extraction results")
    counts = output["Extraction status"].value_counts().to_dict() if not output.empty else {}
    successful = int(output["Extraction status"].isin(["OK", "Partial"]).sum()) if not output.empty else 0
    x, y, z, w = st.columns(4)
    x.metric("Profiles discovered", len(profile_urls))
    y.metric("Profiles processed", len(output))
    z.metric("Profiles with data", successful)
    w.metric("Downloaded photos", len(all_photos))
    st.write("Status breakdown:", counts)
    if not output.empty:
        st.dataframe(output, use_container_width=True)
    st.subheader("Photo collection diagnostics")
    if photo_diagnostics:
        photo_diag_frame = pd.DataFrame(photo_diagnostics)
        st.dataframe(photo_diag_frame, use_container_width=True)
        photo_result_counts = photo_diag_frame["Result"].value_counts().to_dict()
        st.write("Photo results:", photo_result_counts)
    else:
        st.info("No photo download attempts were recorded.")

    st.subheader("Discovery / fetch diagnostics")
    if not diagnostics.empty:
        st.dataframe(diagnostics, use_container_width=True)
    else:
        st.success("No discovery-page errors recorded.")
    if all_photos:
        st.caption(f"{len(all_photos)} gallery photos downloaded. They will be embedded as actual images in the Photos worksheet of the Excel workbook.")
    if config.get("remove_owned_watermarks", False):
        processed = sum("processed" in photo.get("Watermark processing", "") for photo in all_photos)
        st.caption(f"Owned-watermark processing: {processed} image(s) had confident watermark matches; all other images were kept unchanged.")
    st.caption("Age is extracted from explicit age fields or age-labelled text, with a directory-card fallback. Individual routes such as /each-escort/ are recognised as profile pages. One verified mobile number maximum is recorded per profile. Only validated profile/gallery photographs are embedded; generic social images, icons and placeholders are excluded. Photos are deduplicated within each profile, not across different profiles; there is no per-profile image-count cap; downloads remain subject to the 15 MB per-image and 100 MB total workbook safety limits.")
    safe = re.sub(r"[^a-zA-Z0-9_-]+", "_", config_name)
    st.download_button("Download Excel report (photos in the Photos column)", data=export_excel(output, diagnostics, all_photos), file_name=f"{safe}_profile_research.xlsx", mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    st.download_button("Download profiles CSV", data=output.to_csv(index=False).encode("utf-8-sig"), file_name=f"{safe}_profiles.csv", mime="text/csv")
    st.download_button("Download discovery diagnostics CSV", data=diagnostics.to_csv(index=False).encode("utf-8-sig"), file_name=f"{safe}_discovery_diagnostics.csv", mime="text/csv")

