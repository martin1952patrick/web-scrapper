"""Focused, testable extraction helpers for profile pages and directory cards."""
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


def extract_age(soup_or_node, configured_selectors=None):
    """Extract an explicitly stated adult age; never calculate age from a birth date."""
    selectors = configured_selectors or AGE_SELECTORS
    for selector in selectors:
        try:
            nodes = soup_or_node.select(selector)
        except Exception:
            continue
        for node in nodes:
            value = _node_text(node)
            age = _age_from_text(value, allow_bare_number=True)
            if age:
                return age
    # Fall back only to explicit age-labelled wording in the visible text.
    try:
        text = soup_or_node.get_text(" ", strip=True)
    except Exception:
        text = str(soup_or_node or "")
    return _age_from_text(text, allow_bare_number=False)


def _largest_srcset_url(srcset):
    candidates = []
    for part in str(srcset or "").split(","):
        bits = part.strip().split()
        if not bits:
            continue
        score = 0
        if len(bits) > 1:
            descriptor = bits[1].lower()
            match = re.match(r"(\d+(?:\.\d+)?)(w|x)", descriptor)
            if match:
                score = float(match.group(1)) * (1 if match.group(2) == "w" else 1000)
        candidates.append((score, bits[0]))
    return max(candidates, default=(0, ""))[1]


def photo_urls(soup, page_url, configured_selectors=None, fallback_selectors=None):
    """Return unique, likely profile-gallery image URLs; never use generic OG images."""
    urls = []
    selectors = []
    for configured in (configured_selectors, fallback_selectors):
        candidates = [configured] if isinstance(configured, str) else (configured or [])
        for selector in candidates:
            if selector and selector not in selectors:
                selectors.append(selector)
    for selector in selectors:
        try:
            nodes = soup.select(selector)
        except Exception:
            continue
        for node in nodes:
            if getattr(node, "name", "") != "img":
                continue
            raw = (
                node.get("data-src") or node.get("data-lazy-src")
                or node.get("data-original") or node.get("data-original-src")
                or _largest_srcset_url(node.get("data-srcset") or node.get("srcset")) or node.get("src")
            )
            if not raw:
                continue
            context = " ".join([
                str(node.get("alt", "")), str(node.get("title", "")),
                " ".join(node.get("class", [])) if isinstance(node.get("class"), list) else str(node.get("class", "")),
                str(node.get("id", "")), str(raw),
            ])
            parent = node.parent
            for _ in range(2):
                if parent is None or not getattr(parent, "attrs", None):
                    break
                context += " " + str(parent.get("class", "")) + " " + str(parent.get("id", ""))
                parent = parent.parent
            if REJECT_IMAGE_CONTEXT.search(context):
                continue
            try:
                width = int(node.get("width") or 0)
                height = int(node.get("height") or 0)
                if (width and width < 180) or (height and height < 180):
                    continue
            except (TypeError, ValueError):
                continue
            image_url = urljoin(page_url, str(raw).strip())
            parsed = urlparse(image_url)
            if parsed.scheme not in {"http", "https"} or image_url in urls:
                continue
            if parsed.path.lower().endswith((".svg", ".ico", ".gif")):
                continue
            urls.append(image_url)
        if urls:
            break
    return urls
