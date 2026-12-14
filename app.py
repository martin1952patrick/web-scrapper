
import json, time, re, io
from pathlib import Path
from urllib.parse import urlparse, urljoin
import requests
import pandas as pd
import streamlit as st
from bs4 import BeautifulSoup
from urllib.robotparser import RobotFileParser

APP_DIR = Path(__file__).parent
CONFIG_DIR = APP_DIR / "configs"
OUTPUT_DIR = APP_DIR / "output"
IMAGE_DIR = OUTPUT_DIR / "images"
CONFIG_DIR.mkdir(exist_ok=True)
OUTPUT_DIR.mkdir(exist_ok=True)
IMAGE_DIR.mkdir(exist_ok=True)

st.set_page_config(page_title="Profile Extractor", page_icon="📋", layout="wide")
st.title("Profile Extractor")
st.caption("Bulk extraction for websites and data sources you are authorised to access.")

def load_configs():
    configs = {}
    for p in CONFIG_DIR.glob("*.json"):
        try:
            configs[p.stem] = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            pass
    return configs

def robots_allowed(url, user_agent):
    parsed = urlparse(url)
    robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
    rp = RobotFileParser()
    rp.set_url(robots_url)
    try:
        rp.read()
        return rp.can_fetch(user_agent, url), robots_url
    except Exception:
        # Fail closed when robots.txt cannot be checked.
        return False, robots_url

def select_text(soup, selector):
    if not selector:
        return ""
    el = soup.select_one(selector)
    return el.get_text(" ", strip=True) if el else ""

def safe_filename(value):
    value = re.sub(r"[^A-Za-z0-9._-]+", "_", value or "profile")
    return value[:80] or "profile"

def extract_one(url, cfg, headers, download_images, delay):
    allowed, robots_url = robots_allowed(url, headers.get("User-Agent", "*"))
    if not allowed:
        return {"Source URL": url, "Status": f"Skipped: robots.txt disallows or could not be checked ({robots_url})"}

    r = requests.get(url, headers=headers, timeout=20)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")

    row = {"Source URL": url, "Status": "OK"}
    for field, selector in cfg.get("fields", {}).items():
        row[field] = select_text(soup, selector)

    image_selector = cfg.get("image_selector", "")
    image_el = soup.select_one(image_selector) if image_selector else None
    image_url = ""
    if image_el:
        image_url = image_el.get("src") or image_el.get("data-src") or ""
        if image_url:
            image_url = urljoin(url, image_url)
    row["Image URL"] = image_url
    row["Downloaded image"] = ""

    if download_images and image_url:
        # Preserve the source image unchanged; no watermark removal or image alteration.
        img_response = requests.get(image_url, headers=headers, timeout=20)
        img_response.raise_for_status()
        content_type = img_response.headers.get("Content-Type", "")
        if not content_type.startswith("image/"):
            raise ValueError("Image URL did not return an image.")
        ext = Path(urlparse(image_url).path).suffix or ".jpg"
        name = safe_filename(row.get("Name", "")) + "_" + str(abs(hash(url))) + ext
        out_path = IMAGE_DIR / name
        out_path.write_bytes(img_response.content)
        row["Downloaded image"] = str(out_path.relative_to(APP_DIR))
    time.sleep(delay)
    return row

configs = load_configs()
if not configs:
    st.warning("No site configurations found. Add a JSON configuration in the configs folder; see README.md.")
    st.stop()

site = st.selectbox("Choose website configuration", list(configs.keys()))
cfg = configs[site]
st.write("Configured domain:", cfg.get("domain", "Not specified"))
st.info("Only use this tool where you have permission and a lawful basis to collect the information. Do not use it to collect sensitive personal data or bypass logins, paywalls, CAPTCHAs, rate limits, or access controls.")

uploaded = st.file_uploader("Upload a CSV or Excel file containing a column named URL", type=["csv", "xlsx"])
pasted = st.text_area("Or paste profile URLs (one per line)", height=130)
download_images = st.checkbox("Download images only if I have permission to reproduce them (images are saved unchanged)", value=False)
delay = st.slider("Delay between pages (seconds)", min_value=2, max_value=15, value=5)
run = st.button("Start extraction", type="primary")

if run:
    urls = []
    if uploaded:
        if uploaded.name.lower().endswith(".csv"):
            df_in = pd.read_csv(uploaded)
        else:
            df_in = pd.read_excel(uploaded)
        if "URL" not in df_in.columns:
            st.error("Input file must contain a column named URL.")
            st.stop()
        urls.extend(df_in["URL"].dropna().astype(str).tolist())
    urls.extend([x.strip() for x in pasted.splitlines() if x.strip()])
    urls = list(dict.fromkeys(urls))
    if not urls:
        st.error("Upload a URL file or paste at least one URL.")
        st.stop()

    domain = cfg.get("domain", "").lower().replace("https://", "").replace("http://", "").strip("/")
    bad = [u for u in urls if urlparse(u).netloc.lower() != domain]
    if bad:
        st.error(f"{len(bad)} URL(s) do not match the configured domain ({domain}). Use the correct configuration.")
        st.stop()

    headers = {"User-Agent": "ProfileExtractor/1.0 (authorised research; contact: replace-with-your-email)"}
    results = []
    progress = st.progress(0)
    status = st.empty()
    for i, url in enumerate(urls, 1):
        status.write(f"Processing {i}/{len(urls)}: {url}")
        try:
            results.append(extract_one(url, cfg, headers, download_images, delay))
        except Exception as e:
            results.append({"Source URL": url, "Status": f"Error: {type(e).__name__}: {e}"})
        progress.progress(i / len(urls))

    out_df = pd.DataFrame(results)
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        out_df.to_excel(writer, index=False, sheet_name="Profiles")
        ws = writer.sheets["Profiles"]
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
        for col in ws.columns:
            max_len = min(max(len(str(c.value or "")) for c in col) + 2, 55)
            ws.column_dimensions[col[0].column_letter].width = max_len
    output.seek(0)
    st.success(f"Finished. Processed {len(urls)} URL(s).")
    st.download_button("Download Excel results", data=output, file_name=f"{site}_profiles.xlsx",
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    st.dataframe(out_df, use_container_width=True)
