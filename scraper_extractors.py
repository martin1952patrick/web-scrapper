"""General-purpose, domain-agnostic extraction helpers for profile pages."""
import json
import re
from urllib.parse import urljoin, urlparse


AGE_SELECTORS = [
    "[itemprop='age']", "[data-age]", ".profile-age", ".age",
    "[class*='age']", "meta[property='profile:age']",
]
REJECT_IMAGE_CONTEXT = re.compile(
    r"logo|avatar|placeholder|default[-_ ]?image|sprite|favicon|icon|"
    r"banner|flag|social|love|heart|favo[u]?rite|like|reaction|emoji",
    re.I,
)

FIELD_ALIASES = {
    "display_name": ("name", "profile name", "stage name", "full name"),
    "age": ("age", "years old"),
    "neighbourhood": ("location", "neighbourhood", "neighborhood", "area", "suburb", "locality"),
    "estate_area": ("estate", "area", "neighbourhood", "neighborhood", "suburb"),
    "city_county": ("city", "town", "county", "region", "state"),
    "country": ("country",),
    "phone": ("phone", "phone number", "mobile", "telephone", "contact number", "whatsapp"),
    "category": ("category", "type"),
    "availability": ("availability", "status", "working hours"),
    "languages": ("languages", "language"),
    "services": ("services", "service offered", "offers"),
    "rating": ("rating", "public rating"),
    "review_count": ("reviews", "review count", "ratings count"),
    "description": ("description", "about", "bio", "profile description"),
}


def _node_text(node):
    if node is None:
        return ""
    if getattr(node, "name", "") == "meta":
        return str(node.get("content", "") or "")
    for attr in ("data-age", "content", "datetime", "aria-label"):
        value = node.get(attr) if hasattr(node, "get") else None
        if value:
            return str(value)
    return node.get_text(" ", strip=True) if hasattr(node, "get_text") else str(node)


def _age_from_text(value, allow_bare_number=False):
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    patterns = [
        r"\bage\s*[:\-]?\s*(\d{2})\b",
        r"\b(\d{2})\s*(?:years?\s*old|years?|yrs?\.?)(?:\b|$)",
    ]
    for pattern in patterns:
        match = re.search(pattern, text, re.I)
        if match:
            age = int(match.group(1))
            return str(age) if 18 <= age <= 99 else ""
    if allow_bare_number and re.fullmatch(r"\d{2}", text):
        age = int(text)
        return str(age) if 18 <= age <= 99 else ""
    return ""


def _walk_json(value):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from _walk_json(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk_json(child)


def structured_profile_data(soup):
    """Read common Schema.org/JSON-LD profile fields without assuming a domain."""
    records = []
    for script in soup.select("script[type='application/ld+json']"):
        raw = script.string or script.get_text()
        if not raw:
            continue
        try:
            parsed = json.loads(raw.strip())
        except (TypeError, ValueError):
            continue
        for item in _walk_json(parsed):
            kind = item.get("@type", "")
            kinds = kind if isinstance(kind, list) else [kind]
            if any(str(k).lower() in {"person", "profilepage", "localbusiness", "organization"} for k in kinds) or any(
                key in item for key in ("telephone", "address", "description", "age", "knowsLanguage", "makesOffer")
            ):
                records.append(item)

    result = {}
    for item in records:
        for key in ("name", "age", "telephone", "description", "category", "image", "knowsLanguage", "availability", "ratingValue", "reviewCount"):
            value = item.get(key)
            if value and key not in result:
                result[key] = value
        address = item.get("address")
        if isinstance(address, dict):
            for source, target in (
                ("addressLocality", "neighbourhood"),
                ("addressRegion", "city_county"),
                ("addressCountry", "country"),
                ("streetAddress", "estate_area"),
            ):
                if address.get(source) and target not in result:
                    result[target] = address[source]
        elif isinstance(address, str) and address:
            result.setdefault("neighbourhood", address)
        if item.get("ratingValue") and "rating" not in result:
            result["rating"] = item["ratingValue"]
        if item.get("reviewCount") and "reviewCount" not in result:
            result["reviewCount"] = item["reviewCount"]
        offers = item.get("makesOffer") or item.get("offers")
        if offers and "services" not in result:
            result["services"] = offers
    return result


def _string_value(value):
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, list):
        return "; ".join(filter(None, (_string_value(v) for v in value)))
    if isinstance(value, dict):
        for key in ("name", "value", "telephone", "url", "address"):
            if value.get(key):
                return _string_value(value[key])
        return ""
    return ""


def extract_labeled_value(soup, field):
    """Find values in definition lists, tables, and label/value sibling layouts."""
    aliases = FIELD_ALIASES.get(field, (field,))
    wanted = {re.sub(r"[^a-z0-9]+", " ", a.lower()).strip() for a in aliases}
    for label in soup.select("dt, th, label, .label, [class*='label'], strong, b"):
        label_text = re.sub(r"[^a-z0-9]+", " ", label.get_text(" ", strip=True).lower()).strip().rstrip(":")
        if not label_text or not any(label_text == a or label_text.startswith(a + " ") for a in wanted):
            continue
        value = ""
        if label.name == "dt":
            sibling = label.find_next_sibling("dd")
            value = sibling.get_text(" ", strip=True) if sibling else ""
        elif label.name == "th":
            sibling = label.find_next("td")
            value = sibling.get_text(" ", strip=True) if sibling else ""
        else:
            sibling = label.find_next_sibling()
            if sibling:
                value = sibling.get_text(" ", strip=True)
            if not value and label.parent:
                parent_text = label.parent.get_text(" ", strip=True)
                value = re.sub(re.escape(label.get_text(" ", strip=True)), "", parent_text, count=1).strip(" :-")
        if value and len(value) <= 500:
            return re.sub(r"\s+", " ", value).strip()

    # Explicit inline forms such as "Age: 25" or "Location - Westlands".
    visible = soup.get_text(" ", strip=True)
    for alias in aliases:
        match = re.search(r"(?i)(?:^|[\s|,;])" + re.escape(alias) + r"\s*[:\-]\s*([^|;,]{1,120})", visible)
        if match:
            return match.group(1).strip()
    return ""


def extract_age(soup_or_node, configured_selectors=None):
    """Extract explicitly stated adult age; never calculate age from date of birth."""
    selectors = configured_selectors or AGE_SELECTORS
    for selector in selectors:
        try:
            nodes = soup_or_node.select(selector)
        except Exception:
            continue
        for node in nodes:
            age = _age_from_text(_node_text(node), allow_bare_number=True)
            if age:
                return age
    if hasattr(soup_or_node, "select"):
        structured = structured_profile_data(soup_or_node)
        age = _age_from_text(_string_value(structured.get("age")), allow_bare_number=True)
        if age:
            return age
        labelled = extract_labeled_value(soup_or_node, "age")
        age = _age_from_text(labelled, allow_bare_number=False)
        if age:
            return age
    try:
        text = soup_or_node.get_text(" ", strip=True)
    except Exception:
        text = str(soup_or_node or "")
    return _age_from_text(text, allow_bare_number=False)



def clean_location_value(value):
    """Reject location-picker configuration and return one concise location."""
    raw = re.sub(r"\s+", " ", str(value or "")).strip()
    if not raw:
        return ""
    blocked = (
        "search location", "byroot", "populardistricts", "popularemirates",
        "popularareas", '"rows"', '"items"', '"scopeRoot"', '"siteUrl"',
        "choose a location", "no locations available",
    )
    lowered = raw.lower()
    if len(raw) > 180 or any(token.lower() in lowered for token in blocked):
        return ""
    if raw.startswith(("{", "[", "<")) or "{" in raw or "}" in raw:
        return ""
    for part in re.split(r"[;|\n]+", raw):
        candidate = re.sub(r"\s+", " ", part).strip(" ,:-")
        if candidate and len(candidate) <= 80 and not any(
            token.lower() in candidate.lower() for token in blocked
        ):
            return candidate
    return ""



COUNTRY_NAMES = {
    "kenya": "Kenya", "ke": "Kenya",
    "tanzania": "Tanzania", "united republic of tanzania": "Tanzania", "tz": "Tanzania",
    "uganda": "Uganda", "ug": "Uganda",
    "rwanda": "Rwanda", "rw": "Rwanda",
    "burundi": "Burundi", "bi": "Burundi",
    "nigeria": "Nigeria", "ng": "Nigeria",
    "ghana": "Ghana", "gh": "Ghana",
    "south africa": "South Africa", "za": "South Africa",
    "united kingdom": "United Kingdom", "uk": "United Kingdom", "gb": "United Kingdom",
    "united states": "United States", "usa": "United States", "us": "United States",
    "united arab emirates": "United Arab Emirates", "uae": "United Arab Emirates", "ae": "United Arab Emirates",
    "india": "India", "in": "India",
    "ethiopia": "Ethiopia", "et": "Ethiopia",
    "somalia": "Somalia", "so": "Somalia",
    "zambia": "Zambia", "zm": "Zambia",
    "zimbabwe": "Zimbabwe", "zw": "Zimbabwe",
}


def normalize_country_value(value):
    """Reduce noisy contact-panel text to a country name only."""
    raw = re.sub(r"\s+", " ", str(value or "")).strip()
    if not raw:
        return ""
    lowered = raw.casefold()
    for alias in sorted(COUNTRY_NAMES, key=len, reverse=True):
        if re.search(r"(?<![a-z])" + re.escape(alias) + r"(?![a-z])", lowered):
            return COUNTRY_NAMES[alias]
    return ""


def normalize_review_count(value):
    """Return a numeric review count only; discard prompts and empty-state copy."""
    raw = re.sub(r"\s+", " ", str(value or "")).strip()
    if not raw:
        return ""
    if re.fullmatch(r"\d+", raw):
        return raw
    match = re.search(r"(?<!\d)(\d+)\s*(?:reviews?|ratings?)(?![a-z])", raw, re.I)
    if match:
        return match.group(1)
    match = re.search(r"(?:reviews?|ratings?)\s*[:(]?\s*(\d+)", raw, re.I)
    return match.group(1) if match else ""

def extract_location_value(soup, configured_selectors=None):
    """Try every location selector until a concise real-world value is found."""
    candidates = configured_selectors if isinstance(configured_selectors, (list, tuple)) else [configured_selectors]
    for selector in candidates:
        if not selector:
            continue
        try:
            nodes = soup.select(selector)
        except Exception:
            continue
        for node in nodes:
            value = clean_location_value(_node_text(node))
            if value:
                return value
    return ""


def _largest_srcset_url(srcset):
    candidates = []
    for part in str(srcset or "").split(","):
        bits = part.strip().split()
        if not bits:
            continue
        score = 0
        if len(bits) > 1:
            match = re.match(r"(\d+(?:\.\d+)?)(w|x)", bits[1].lower())
            if match:
                score = float(match.group(1)) * (1 if match.group(2) == "w" else 1000)
        candidates.append((score, bits[0]))
    return max(candidates, default=(0, ""))[1]


def transfer_browser_cookies(cookies, cookie_jar):
    """Copy Playwright cookies into a requests cookie jar for image downloads."""
    for cookie in cookies or []:
        name = str(cookie.get("name") or "").strip()
        value = str(cookie.get("value") or "")
        if not name:
            continue
        options = {"path": cookie.get("path") or "/"}
        domain = cookie.get("domain")
        if domain:
            options["domain"] = domain
        if cookie.get("secure"):
            options["secure"] = True
        cookie_jar.set(name, value, **options)


def photo_urls(soup, page_url, configured_selectors=None, fallback_selectors=None):
    """Return likely profile/gallery image URLs from common HTML and lazy-load patterns."""
    selectors, seen_selectors = [], set()
    for configured in (configured_selectors, fallback_selectors):
        candidates = [configured] if isinstance(configured, str) else (configured or [])
        for selector in candidates:
            if selector and selector not in seen_selectors:
                seen_selectors.add(selector)
                selectors.append(selector)

    # Common gallery implementations used by WordPress themes and JS sliders.
    semantic_selectors = [
        "[class*='gallery'] img", "[id*='gallery'] img",
        "[class*='photo'] img", "[id*='photo'] img",
        "[class*='photos'] img", "[class*='slider'] img",
        "[class*='swiper'] img", ".swiper-slide img",
        ".slick-slide img", ".owl-item img", "[data-gallery] img",
    ]
    container_selectors = [
        "[class*='gallery']", "[id*='gallery']",
        "[class*='photo']", "[id*='photo']",
        "[class*='slider']", "[data-gallery]",
        "[data-background-image]",
    ]
    selectors.extend(s for s in semantic_selectors if s not in seen_selectors)

    urls = []
    image_nodes, seen_nodes = [], set()
    for selector in selectors:
        try:
            matches = soup.select(selector)
        except Exception:
            continue
        for node in matches:
            if id(node) not in seen_nodes:
                seen_nodes.add(id(node))
                image_nodes.append(node)

    # Background-image galleries and anchors without a nested img are also common.
    for selector in container_selectors:
        try:
            matches = soup.select(selector)
        except Exception:
            continue
        for node in matches:
            if id(node) not in seen_nodes:
                seen_nodes.add(id(node))
                image_nodes.append(node)
            try:
                for anchor in node.select("a[href]"):
                    if id(anchor) not in seen_nodes:
                        seen_nodes.add(id(anchor))
                        image_nodes.append(anchor)
            except Exception:
                pass

    image_extensions = (".jpg", ".jpeg", ".png", ".webp", ".avif", ".bmp")
    for node in image_nodes:
        name = getattr(node, "name", "")
        if name not in {"img", "source", "a"} and not (
            node.get("style") or node.get("data-browser-background")
        ):
            continue

        candidates = []
        if name == "a":
            candidates.extend([node.get("data-full"), node.get("href")])
        if name == "source":
            srcset = node.get("data-srcset") or node.get("srcset")
            if srcset:
                candidates.append(_largest_srcset_url(srcset))
            candidates.extend([
                node.get("data-browser-current-src"), node.get("data-src"), node.get("src")
            ])
        if name == "img":
            srcset = (
                node.get("data-lazy-srcset") or node.get("data-original-srcset")
                or node.get("data-srcset") or node.get("srcset")
            )
            picture = node.find_parent("picture")
            if picture:
                for source in picture.find_all("source"):
                    source_set = source.get("data-srcset") or source.get("srcset")
                    if source_set:
                        candidates.append(_largest_srcset_url(source_set))
            candidates.extend([
                node.get("data-browser-current-src"),
                node.get("data-full"), node.get("data-full-src"),
                node.get("data-large"), node.get("data-large_image"),
                node.get("data-zoom"), node.get("data-zoom-image"),
                node.get("data-original"), node.get("data-original-src"),
                node.get("data-lazy-src"), node.get("data-src"),
                node.get("data-lazy"), node.get("data-flickity-lazyload"),
                node.get("data-echo"), node.get("data-ks-lazyload"),
                node.get("data-image"), node.get("data-url"),
                _largest_srcset_url(srcset) if srcset else "",
                node.get("src"),
            ])
            anchor = node.find_parent("a", href=True)
            if anchor:
                linked = str(anchor.get("href") or "").strip()
                if urlparse(urljoin(page_url, linked)).path.lower().endswith(image_extensions):
                    candidates.insert(0, linked)

        # CSS background galleries and data-background lazy-load conventions.
        for attr in (
            "data-browser-background", "data-background", "data-background-image",
            "data-bg", "data-image"
        ):
            if node.get(attr):
                candidates.insert(0, node.get(attr))
        style = str(node.get("style") or "")
        candidates.extend(re.findall(r"url\(\s*['\"]?(.*?)['\"]?\s*\)", style, re.I))

        raw = next(
            (str(candidate).strip() for candidate in candidates
             if candidate and not str(candidate).strip().lower().startswith(("data:", "javascript:"))),
            "",
        )
        if not raw:
            continue

        context_parts = [
            str(node.get("alt", "")), str(node.get("title", "")),
            " ".join(node.get("class", [])) if isinstance(node.get("class"), list) else str(node.get("class", "")),
            str(node.get("id", "")), str(raw),
        ]
        parent = node.parent
        for _ in range(4):
            if parent is None or not getattr(parent, "attrs", None):
                break
            context_parts.extend([str(parent.get("class", "")), str(parent.get("id", ""))])
            parent = parent.parent
        if REJECT_IMAGE_CONTEXT.search(" ".join(context_parts)):
            continue

        image_url = urljoin(page_url, raw)
        parsed = urlparse(image_url)
        if parsed.scheme not in {"http", "https"} or image_url in urls:
            continue
        if parsed.path.lower().endswith((".svg", ".ico", ".gif")):
            continue
        urls.append(image_url)

    return urls



def extract_nairobiraha_profile_name(soup, structured=None):
    """Extract the profile's own name on Nairobi Raha before generic site headings."""
    # The explicit visible field is authoritative (e.g. "Name: Hamisa Spa").
    labelled = extract_labeled_value(soup, "display_name")
    if labelled:
        return re.sub(r"\\s+", " ", labelled).strip(" :-")

    structured = structured or structured_profile_data(soup)
    structured_name = _string_value(structured.get("name"))
    if structured_name:
        return re.sub(r"\\s+", " ", structured_name).strip(" :-")

    # Only profile-specific heading selectors are considered here. Deliberately
    # exclude document title and broad/global headings that may contain SEO copy.
    for selector in (
        ".profile-name", ".author-name", ".entry-title", ".profile-title",
        "[itemprop='name']", "main h1", "article h1",
    ):
        for node in soup.select(selector):
            value = re.sub(r"\\s+", " ", node.get_text(" ", strip=True)).strip(" :-")
            if value and len(value) <= 100 and not re.search(
                r"escorts?|directory|call girls|kenya #", value, re.I
            ):
                return value
    return ""
