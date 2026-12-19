"""NairobiSpot import client.

Reads the scraper workbook, maps its human-readable columns to NairobiSpot's
ClientProfile field names, and submits JSON to the protected staging API.
The server remains responsible for database writes and review permissions.
"""
import hashlib
import io
import json
import os
import uuid
from urllib.parse import urlparse

import pandas as pd
import requests
import streamlit as st
from openpyxl import load_workbook
from PIL import Image as PILImage

DEFAULT_IMPORT_ENDPOINT = "https://nairobispot.com/api/admin/import/scraped-profiles"
MAX_PROFILES = 200
MAX_IMAGES_PER_PROFILE = 12
MAX_JSON_BYTES = 2_800_000
MAX_IMAGE_BYTES = 15 * 1024 * 1024

REQUIRED_COLUMNS = ["Source URL", "Name"]
PREVIEW_COLUMNS = [
    "Source URL", "Name", "Age", "Phone number", "Category", "Sub-location",
    "Estate / area", "City / town / county", "Country", "Services",
    "Photo count", "Photo URLs", "Extraction status",
]

# Accept older workbooks as well as the standardised current export.
COLUMN_ALIASES = {
    "Display name": "Name",
    "Public business phone": "Phone number",
    "General listing category": "Category",
    "Sub-location / neighbourhood": "Sub-location",
    "General availability category": "Availability",
    "Languages listed": "Languages",
    "Services / offerings listed": "Services",
}


def _secret(name, default=""):
    try:
        value = st.secrets.get(name, default)
        if value:
            return str(value).strip()
    except Exception:
        pass
    return os.getenv(name, default).strip()


def _normalise_url(value):
    value = str(value or "").strip()
    try:
        parsed = urlparse(value)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            return ""
        return value
    except ValueError:
        return ""


def _split_values(value):
    if isinstance(value, list):
        raw = value
    else:
        raw = str(value or "").replace("\n", ";").split(";")
    return list(dict.fromkeys(str(item).strip() for item in raw if str(item).strip()))


def _normalise_columns(frame):
    rename = {}
    for old, new in COLUMN_ALIASES.items():
        if old in frame.columns and new not in frame.columns:
            rename[old] = new
    return frame.rename(columns=rename).fillna("")


def _extract_embedded_images(uploaded_file):
    """Extract actual photo bytes embedded in the Photos worksheet.

    The Photos worksheet is authoritative because it contains every gallery image.
    Profiles-sheet primary thumbnails are used only as a fallback for older exports.
    """
    uploaded_file.seek(0)
    workbook = load_workbook(io.BytesIO(uploaded_file.getvalue()), data_only=True)
    images_by_profile = {}

    def add_images(worksheet, source_column=1, photo_number_column=3):
        for image in getattr(worksheet, "_images", []):
            try:
                row_number = image.anchor._from.row + 1
                source_url = _normalise_url(worksheet.cell(row=row_number, column=source_column).value)
                if not source_url:
                    continue
                image_bytes = image._data()
                if not image_bytes or len(image_bytes) > MAX_IMAGE_BYTES:
                    continue
                with PILImage.open(io.BytesIO(image_bytes)) as decoded:
                    image_format = (decoded.format or "").upper()
                    decoded.verify()
                mime_by_format = {
                    "JPEG": ("image/jpeg", "jpg"),
                    "PNG": ("image/png", "png"),
                    "GIF": ("image/gif", "gif"),
                    "WEBP": ("image/webp", "webp"),
                }
                if image_format not in mime_by_format:
                    continue
                content_type, extension = mime_by_format[image_format]
                digest = hashlib.sha256(image_bytes).hexdigest()
                existing = images_by_profile.setdefault(source_url, [])
                if any(item["sha256"] == digest for item in existing):
                    continue
                raw_number = worksheet.cell(row=row_number, column=photo_number_column).value
                try:
                    photo_number = int(raw_number)
                except (TypeError, ValueError):
                    photo_number = len(existing) + 1
                existing.append({
                    "bytes": image_bytes,
                    "content_type": content_type,
                    "filename": f"photo-{photo_number}.{extension}",
                    "photo_number": photo_number,
                    "sha256": digest,
                })
            except Exception:
                # A damaged/unsupported embedded image must not prevent other rows importing.
                continue

    if "Photos" in workbook.sheetnames:
        add_images(workbook["Photos"])
    if not images_by_profile and "Profiles" in workbook.sheetnames:
        # Locate the embedded primary-photo column by its heading so adding new
        # profile fields (such as Age) cannot silently break older-workbook fallback.
        profiles_sheet = workbook["Profiles"]
        headers = [str(cell.value or "").strip() for cell in profiles_sheet[1]]
        photo_column = headers.index("Photos") + 1 if "Photos" in headers else 19
        add_images(profiles_sheet, source_column=1, photo_number_column=photo_column)
    return images_by_profile


def _inspect_workbook(uploaded_file):
    uploaded_file.seek(0)
    try:
        book = pd.ExcelFile(uploaded_file, engine="openpyxl")
    except Exception as exc:
        raise ValueError(f"Could not read this Excel workbook: {exc}") from exc
    if "Profiles" not in book.sheet_names:
        raise ValueError("The workbook must contain a worksheet named 'Profiles'.")
    frame = _normalise_columns(pd.read_excel(book, sheet_name="Profiles", dtype=str))
    missing = [column for column in REQUIRED_COLUMNS if column not in frame.columns]
    if missing:
        raise ValueError("Missing required Profiles columns: " + ", ".join(missing))
    if len(frame) > MAX_PROFILES:
        raise ValueError(f"A single import is limited to {MAX_PROFILES} profile rows.")

    photos_by_profile = {}
    if "Photos" in book.sheet_names:
        photos = pd.read_excel(book, sheet_name="Photos", dtype=str).fillna("")
        if {"Source URL", "Image URL"}.issubset(photos.columns):
            for _, photo in photos.iterrows():
                source = _normalise_url(photo.get("Source URL"))
                image = _normalise_url(photo.get("Image URL"))
                if source and image and urlparse(image).scheme == "https":
                    photos_by_profile.setdefault(source, []).append(image)
    embedded_images_by_profile = _extract_embedded_images(uploaded_file)
    uploaded_file.seek(0)
    return frame, book.sheet_names, photos_by_profile, embedded_images_by_profile


def _profile_image_urls(row, photos_by_profile):
    source = _normalise_url(row.get("Source URL", ""))
    candidates = _split_values(row.get("Photo URLs", ""))
    candidates.extend(photos_by_profile.get(source, []))
    valid = []
    for candidate in candidates:
        image = _normalise_url(candidate)
        if image and urlparse(image).scheme == "https" and image not in valid:
            valid.append(image)
    return valid[:MAX_IMAGES_PER_PROFILE]


def _validate_rows(frame, photos_by_profile, embedded_images_by_profile=None):
    checks = []
    seen_urls = set()
    for idx, row in frame.iterrows():
        excel_row = idx + 2
        source_url = _normalise_url(row.get("Source URL", ""))
        name = str(row.get("Name", "")).strip()
        issues = []
        if not source_url:
            issues.append("Missing or invalid source URL")
        if not name:
            issues.append("Missing name")
        if source_url and source_url in seen_urls:
            issues.append("Duplicate source URL in this workbook")
        if source_url:
            seen_urls.add(source_url)
        checks.append({
            "Excel row": excel_row,
            "Name": name,
            "Phone number": str(row.get("Phone number", "")).strip(),
            "Source URL": source_url or str(row.get("Source URL", "")),
            "Photos": len((embedded_images_by_profile or {}).get(source_url, [])) or len(_profile_image_urls(row, photos_by_profile)),
            "Validation": "Ready" if not issues else "; ".join(issues),
        })
    return pd.DataFrame(checks)


def _to_api_profile(row, photos_by_profile):
    source_url = _normalise_url(row.get("Source URL", ""))
    name = str(row.get("Name", "")).strip()
    phone = str(row.get("Phone number", "")).strip()
    try:
        parsed_age = int(float(str(row.get("Age", "")).strip()))
        age = parsed_age if 18 <= parsed_age <= 99 else None
    except (TypeError, ValueError):
        age = None
    category = _split_values(row.get("Category", ""))
    services = _split_values(row.get("Services", ""))
    languages = _split_values(row.get("Languages", ""))
    image_urls = _profile_image_urls(row, photos_by_profile)

    # These keys intentionally match NairobiSpot's ClientProfile interface.
    category_choice = next(
        (value for value in category if value in {"Female", "Male", "Gay", "Transgender"}),
        None,
    )
    availability = str(row.get("Availability", "")).strip()
    working_availability = availability if availability in {"Mon - Fri", "Weekend Only", "24/7"} else None
    try:
        rating = float(row.get("Public rating")) if str(row.get("Public rating", "")).strip() else None
    except (TypeError, ValueError):
        rating = None
    try:
        review_count = int(float(row.get("Review count"))) if str(row.get("Review count", "")).strip() else None
    except (TypeError, ValueError):
        review_count = None

    profile_data = {
        "name": name,
        "businessName": name,
        "phone": phone,
        "age": age,
        "email": "",
        "county": str(row.get("City / town / county", "")).strip(),
        "road": "",
        "subcounty": "",
        "division": str(row.get("Estate / area", "")).strip(),
        "location": str(row.get("Estate / area", "") or row.get("Sub-location", "")).strip(),
        "subLocation": str(row.get("Sub-location", "")).strip(),
        "description": " | ".join(
            part for part in [
                availability,
                "Languages: " + ", ".join(languages) if languages else "",
                "Services: " + ", ".join(services) if services else "",
            ] if part
        ),
        "category": category_choice,
        "categories": category,
        "workingAvailability": working_availability,
        "availability": availability,
        "languages": languages,
        "servicesOffered": services,
        "rating": rating,
        "reviewCount": review_count,
        "videoAvailable": str(row.get("Video available (yes/no)", "")).strip().lower() == "yes",
        "media": [
            {"id": f"scraped-{index + 1}", "type": "image", "url": url, "alt": name}
            for index, url in enumerate(image_urls)
        ],
        "avatar": image_urls[0] if image_urls else "",
        "avatarAlt": name,
        "published": False,
        "status": "draft",
        "hidden": False,
        "featured": False,
        "verified": False,
        "elite": False,
        "tier": None,
        "views": 0,
    }
    return {
        "sourceUrl": source_url,
        "stageName": name,
        "profileData": profile_data,
        "imageUrls": image_urls,
    }


def _upload_embedded_images(endpoint, api_token, batch_id, embedded_images_by_profile):
    """Upload embedded Excel photo bytes to NairobiSpot storage and return public URLs."""
    image_endpoint = endpoint.rstrip("/") + "/images"
    headers = {"x-nairobispot-import-key": api_token, "Accept": "application/json"}
    uploaded_urls = {}
    total = sum(len(items) for items in embedded_images_by_profile.values())
    completed = 0
    progress = st.progress(0.0, text="Preparing embedded photos...")
    for source_url, images in embedded_images_by_profile.items():
        uploaded_urls[source_url] = []
        for image in images[:MAX_IMAGES_PER_PROFILE]:
            files = {
                "file": (
                    image["filename"],
                    image["bytes"],
                    image["content_type"],
                )
            }
            data = {
                "batchId": batch_id,
                "sourceUrl": source_url,
                "photoNumber": str(image["photo_number"]),
            }
            response = requests.post(
                image_endpoint,
                headers=headers,
                data=data,
                files=files,
                timeout=(15, 90),
            )
            if response.status_code in (401, 403):
                raise PermissionError("NairobiSpot rejected the image upload key.")
            response.raise_for_status()
            result = response.json()
            public_url = result.get("imageUrl")
            if not result.get("ok") or not isinstance(public_url, str) or not public_url.startswith("https://"):
                raise ValueError("NairobiSpot did not return a valid stored image URL.")
            uploaded_urls[source_url].append(public_url)
            completed += 1
            progress.progress(completed / max(total, 1), text=f"Uploaded {completed} of {total} photos")
    progress.empty()
    return uploaded_urls


def render_import_centre():
    st.divider()
    st.header("NairobiSpot Import Centre")
    st.caption(
        "Send authorised scraper records to NairobiSpot's private staging queue. "
        "Admins review them later under Admin Dashboard → Manage Clients."
    )
    st.info(
        "Imports remain unpublished, unclaimed and unverified. This workflow does "
        "not create seller accounts, generate passwords, or publish listings."
    )

    endpoint = st.text_input(
        "NairobiSpot import API endpoint",
        value=_secret("NAIROBISPOT_IMPORT_URL", DEFAULT_IMPORT_ENDPOINT),
        help="Must be an HTTPS administrator-only endpoint on nairobispot.com.",
    )
    api_token = _secret("NAIROBISPOT_IMPORT_TOKEN")
    if not api_token:
        st.warning("Configure NAIROBISPOT_IMPORT_TOKEN in Streamlit secrets/environment after the server API is deployed.")

    uploaded = st.file_uploader(
        "Upload scraper Excel workbook",
        type=["xlsx"],
        key="nairobispot_import_workbook",
        help="The Profiles and Photos worksheets are read; actual embedded photos are extracted and uploaded to NairobiSpot storage.",
    )
    if uploaded is None:
        st.caption("Upload an .xlsx workbook to validate and preview it before import.")
        return

    try:
        frame, sheet_names, photos_by_profile, embedded_images_by_profile = _inspect_workbook(uploaded)
        validation = _validate_rows(frame, photos_by_profile, embedded_images_by_profile)
    except ValueError as exc:
        st.error(str(exc))
        return

    ready_count = int((validation["Validation"] == "Ready").sum())
    issue_count = len(validation) - ready_count
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Profiles in workbook", len(frame))
    c2.metric("Rows ready", ready_count)
    c3.metric("Rows needing attention", issue_count)
    c4.metric("Workbook sheets", len(sheet_names))
    st.caption("Worksheets found: " + ", ".join(sheet_names))
    embedded_photo_count = sum(len(items) for items in embedded_images_by_profile.values())
    if embedded_photo_count == 0:
        st.warning("No embedded photo files were found in this workbook. Source image URLs will not be uploaded as substitutes; profile records can still be imported without photos.")
    else:
        st.caption(f"{embedded_photo_count} actual embedded photo file(s) ready for upload.")
    st.subheader("Import preview")
    visible_columns = [column for column in PREVIEW_COLUMNS if column in frame.columns]
    st.dataframe(frame[visible_columns], use_container_width=True, hide_index=True)
    st.subheader("Validation")
    st.dataframe(validation, use_container_width=True, hide_index=True)

    st.markdown("**NairobiSpot field mapping**")
    st.markdown(
        "- Name → Name and Stage Name\n"
        "- Phone number → Phone\n"
        "- Estate / area and Sub-location → Division / Location fields\n"
        "- City / town / county → County\n"
        "- Category and Services → Categories and Services Offered\n"
        "- Embedded photo bytes → NairobiSpot listing-media storage → staged media URLs\\n"
        "- Source image URLs are retained only as optional traceability references.\\n"
        "- Every imported record stays unpublished, unclaimed and unverified."
    )

    authority = st.checkbox(
        "I confirm I am authorised to submit this workbook and have the necessary rights, permissions and consent to process the included information."
    )
    confirm_unpublished = st.checkbox(
        "I understand that imported profiles will remain unpublished, unclaimed and unverified until separately reviewed."
    )
    can_submit = bool(
        api_token and endpoint.startswith("https://")
        and urlparse(endpoint).hostname == "nairobispot.com"
        and ready_count > 0 and issue_count == 0
        and authority and confirm_unpublished
    )

    if st.button("Validate and import to NairobiSpot", type="primary", disabled=not can_submit):
        workbook_bytes = uploaded.getvalue()
        checksum = hashlib.sha256(workbook_bytes).hexdigest()
        batch_id = str(uuid.uuid5(uuid.NAMESPACE_URL, checksum))
        headers = {
            "x-nairobispot-import-key": api_token,
            "Idempotency-Key": checksum,
            "Accept": "application/json",
        }
        with st.spinner("Uploading the actual embedded photos to NairobiSpot storage..."):
            try:
                uploaded_photo_urls = _upload_embedded_images(
                    endpoint, api_token, batch_id, embedded_images_by_profile
                )
                profiles = []
                for _, row in frame.iterrows():
                    # Never substitute source image URLs for the embedded file bytes.
                    clean_row = row.copy()
                    clean_row["Photo URLs"] = ""
                    profiles.append(_to_api_profile(clean_row, uploaded_photo_urls))
                payload = {"batchId": batch_id, "profiles": profiles}
                encoded_size = len(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
                if encoded_size > MAX_JSON_BYTES:
                    st.error("The mapped profile data is too large for one request. Split the workbook into smaller batches.")
                    return
                response = requests.post(
                    endpoint,
                    headers=headers,
                    json=payload,
                    timeout=(15, 180),
                )
                if response.status_code in (401, 403):
                    st.error("NairobiSpot rejected the import key or administrator permission.")
                else:
                    response.raise_for_status()
                    result = response.json()
                    st.success(f"NairobiSpot accepted the staging import and stored {sum(len(items) for items in uploaded_photo_urls.values())} actual photos.")
                    st.json(result)
                    st.caption(
                        f"Batch ID: {batch_id}. Open Admin Dashboard → Manage Clients → "
                        "Scraped Profiles to review the imported records."
                    )
            except PermissionError as exc:
                st.error(str(exc))
            except requests.RequestException as exc:
                st.error(f"Import request failed: {exc}")
            except ValueError as exc:
                st.error(f"NairobiSpot returned an invalid JSON response: {exc}")

    if not api_token:
        st.caption("Never place a Supabase service-role key in this scraper. Use only the dedicated import key.")
    elif issue_count:
        st.caption("Fix the validation issues in the workbook and upload the corrected Excel file.")
