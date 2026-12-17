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
from bs4 import BeautifulSoup

APP_DIR = Path(__file__).parent
CONFIG_DIR = APP_DIR / "configs"
CONFIG_DIR.mkdir(exist_ok=True)
APP_VERSION = "4.1"
USER_AGENT = "ConsentBasedDirectoryResearchBot/4.0"
MAX_PROFILES = 200
MAX_DIRECTORY_PAGES = 60
TIMEOUT = (10, 25)
DELAY_DEFAULT = 3

DEFAULT_FIELDS = {
    "display_name": ["h1", "[itemprop='name']", ".profile-name", ".listing-name", ".name"],
    "category": ["[itemprop='category']", ".category", ".profile-category", ".listing-category"],
    "location": ["[itemprop='address']", "address", ".location", ".profile-location", ".listing-location"],
    "description": ["[itemprop='description']", "meta[name='description']", ".description", ".profile-description", ".about"],
    "services": [".services", ".service-list", "[itemprop='makesOffer']"],
    "phone": ["a[href^='tel:']", "[itemprop='telephone']", ".phone", ".contact-phone"],
    "languages": [".languages", ".language-list", "[itemprop='knowsLanguage']"],
    "rating": ["[itemprop='ratingValue']", ".rating", ".rating-value"],
    "review_count": ["[itemprop='reviewCount']", "[itemprop='ratingCount']", ".review-count"],
    "photo_count": [".profile-gallery img", ".listing-gallery img", ".gallery img", "img"],
    "video_available": ["video", "iframe[src*='youtube']", "iframe[src*='vimeo']"],
}
FIELD_LABELS = {
    "display_name": "Display name", "category": "Category", "location": "Location",
    "description": "Description", "services": "Services", "phone": "Phone",
    "languages": "Languages", "rating": "Rating", "review_count": "Review count",
    "photo_count": "Photo count", "video_available": "Video available",
}
DEFAULT_CONFIG = {
    "domain": "example.com",
    "profile_url_pattern": "",
    "profile_link_selectors": ["a[href]"],
    "directory_link_selectors": ["a[href]"],
    "fields": DEFAULT_FIELDS,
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


def extract_profile(url, html, config, fetch_method):
    soup = BeautifulSoup(html, "html.parser")
    configured = config.get("fields", {}) if isinstance(config.get("fields"), dict) else {}
    result = {
        "Source URL": url,
        "Fetched at (UTC)": now_utc(),
        "Fetch method": fetch_method,
        "Extraction status": "",
        "Fields populated": "",
        "Missing fields": "",
        "Diagnostic": "",
    }
    missing = []
    for key, label in FIELD_LABELS.items():
        sels = selectors(configured.get(key)) or DEFAULT_FIELDS[key]
        if key == "photo_count":
            count = 0
            for sel in sels:
                try:
                    count = len(soup.select(sel))
                except Exception:
                    continue
                if count:
                    break
            result[label] = count
            continue
        if key == "video_available":
            found = False
            for sel in sels:
                try:
                    if soup.select_one(sel):
                        found = True
                        break
                except Exception:
                    continue
            result[label] = found
            continue
        vals = select_values(soup, sels)
        if key == "phone":
            # Include only explicit contact fields configured by the site owner.
            vals = [v for v in vals if re.search(r"\+?[\d\s().-]{7,}", v)]
        result[label] = " | ".join(vals)
        if not vals:
            missing.append(label)

    # Photo count 0 and video_available False are valid observations, not missing data.
    populated = len(FIELD_LABELS) - len(missing)
    total = len(FIELD_LABELS)
    result["Fields populated"] = f"{populated}/{total}"
    result["Missing fields"] = ", ".join(missing)
    result["Extraction status"] = "OK" if not missing else ("Partial" if populated else "No profile data")
    if not populated:
        result["Diagnostic"] = "Page loaded but no configured profile fields matched. Review the selectors for this website."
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


def fetch_html(url, session, use_browser):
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
    singular_route = {"escort", "profile", "listing", "provider", "member", "business"}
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


def discover_urls(start_url, config, session, robots_cache, max_profiles, max_pages, delay, progress_callback=None):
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


def export_excel(frame, diagnostics):
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        frame.to_excel(writer, index=False, sheet_name="Profiles")
        diagnostics.to_excel(writer, index=False, sheet_name="Discovery report")
        for ws in writer.book.worksheets:
            ws.freeze_panes = "A2"
            ws.auto_filter.ref = ws.dimensions
            for col in ws.columns:
                width = min(max(len(str(c.value or "")) for c in col) + 2, 55)
                ws.column_dimensions[col[0].column_letter].width = max(width, 12)
    buffer.seek(0)
    return buffer.getvalue()


st.set_page_config(page_title="Consent-based Website Research Scraper", page_icon="🔎", layout="wide")
st.title("Website Profile Research Scraper")
st.caption(f"Version {APP_VERSION} · Automatic same-site link discovery · Maximum {MAX_PROFILES} profiles per run")

st.warning(
    "Use only on websites and records you own or are explicitly authorised to process, with documented consent where personal information is involved. "
    "You are responsible for complying with applicable privacy law and the site's terms. The scraper does not log in, bypass CAPTCHAs, paywalls, access controls, or robots.txt."
)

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
        discovery_progress.progress(min(stats["pages_fetched"] / page_limit, 1.0))
        discovery_status.write(
            f"Discovery: fetched {stats['pages_fetched']} pages; examined {stats['links_examined']} links; "
            f"found {found}/{profile_limit} profile URLs."
        )

    with st.spinner("Discovering profile pages..."):
        profile_urls, discovery_errors, pages_visited, discovery_stats = discover_urls(
            start_url.strip(), config, session, robots_cache, int(max_profiles),
            int(max_pages), int(delay), update_discovery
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
    extraction_progress = st.progress(0)
    extraction_status = st.empty()
    for index, url in enumerate(profile_urls, start=1):
        extraction_status.write(f"Extracting profile {index}/{len(profile_urls)}: {url}")
        allowed, reason = allowed_by_robots(url, robots_cache, session)
        if not allowed:
            rows.append({"Source URL": url, "Fetched at (UTC)": now_utc(), "Fetch method": "", "Extraction status": "Skipped - robots policy", "Fields populated": "0/11", "Missing fields": ", ".join(FIELD_LABELS.values()), "Diagnostic": reason})
        else:
            try:
                html, method = fetch_html(url, session, False)
                rows.append(extract_profile(url, html, config, method))
            except Exception as exc:
                rows.append({"Source URL": url, "Fetched at (UTC)": now_utc(), "Fetch method": "", "Extraction status": "Fetch error", "Fields populated": "0/11", "Missing fields": ", ".join(FIELD_LABELS.values()), "Diagnostic": f"{type(exc).__name__}: {exc}"})
        extraction_progress.progress(index / max(len(profile_urls), 1))
        time.sleep(delay)

    output = pd.DataFrame(rows)
    diagnostics = pd.DataFrame(discovery_errors, columns=["URL", "Result", "Reason"])
    st.subheader("Extraction results")
    counts = output["Extraction status"].value_counts().to_dict() if not output.empty else {}
    successful = int(output["Extraction status"].isin(["OK", "Partial"]).sum()) if not output.empty else 0
    x, y, z, w = st.columns(4)
    x.metric("Profiles discovered", len(profile_urls))
    y.metric("Profiles processed", len(output))
    z.metric("Profiles with data", successful)
    w.metric("Fetch errors / skipped", int(len(output) - successful))
    st.write("Status breakdown:", counts)
    if not output.empty:
        st.dataframe(output, use_container_width=True)
        field_summary = []
        for label in FIELD_LABELS.values():
            present = int(output[label].apply(lambda v: pd.notna(v) and (label in {"Photo count", "Video available"} or str(v).strip() != "")).sum())
            field_summary.append({"Field": label, "Records populated": present, "Records missing": len(output) - present})
        st.subheader("Field completeness")
        st.dataframe(pd.DataFrame(field_summary), use_container_width=True)
    st.subheader("Discovery / fetch diagnostics")
    if not diagnostics.empty:
        st.dataframe(diagnostics, use_container_width=True)
    else:
        st.success("No discovery-page errors recorded.")
    safe = re.sub(r"[^a-zA-Z0-9_-]+", "_", config_name)
    st.download_button("Download Excel report", data=export_excel(output, diagnostics), file_name=f"{safe}_profile_research.xlsx", mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    st.download_button("Download profiles CSV", data=output.to_csv(index=False).encode("utf-8-sig"), file_name=f"{safe}_profiles.csv", mime="text/csv")
    st.download_button("Download discovery diagnostics CSV", data=diagnostics.to_csv(index=False).encode("utf-8-sig"), file_name=f"{safe}_discovery_diagnostics.csv", mime="text/csv")
