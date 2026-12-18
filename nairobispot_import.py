"""NairobiSpot Option C import centre.

The scraper uploads the original XLSX workbook to a protected NairobiSpot
server-side endpoint. The server, not this Streamlit app, owns database writes,
storage uploads, duplicate checks, import logs, and profile-claim workflows.
"""
import hashlib
import os
from urllib.parse import urlparse

import pandas as pd
import requests
import streamlit as st

DEFAULT_IMPORT_ENDPOINT = "https://nairobispot.com/api/admin/import/scraped-profiles"
REQUIRED_COLUMNS = ["Source URL", "Display name"]
PREVIEW_COLUMNS = [
    "Source URL", "Display name", "General listing category",
    "Sub-location / neighbourhood", "Estate / area", "City / town / county",
    "Country", "Public business phone", "Services / offerings listed",
    "Photo count", "Extraction status",
]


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
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return ""
    return value


def _inspect_workbook(uploaded_file):
    uploaded_file.seek(0)
    try:
        book = pd.ExcelFile(uploaded_file, engine="openpyxl")
    except Exception as exc:
        raise ValueError(f"Could not read this Excel workbook: {exc}") from exc
    if "Profiles" not in book.sheet_names:
        raise ValueError("The workbook must contain a worksheet named 'Profiles'.")
    frame = pd.read_excel(book, sheet_name="Profiles", dtype=str).fillna("")
    missing = [column for column in REQUIRED_COLUMNS if column not in frame.columns]
    if missing:
        raise ValueError("Missing required Profiles columns: " + ", ".join(missing))
    if len(frame) > 200:
        raise ValueError("A single import is limited to 200 profile rows.")
    return frame, book.sheet_names


def _validate_rows(frame):
    checks = []
    seen_urls = set()
    for idx, row in frame.iterrows():
        excel_row = idx + 2
        source_url = _normalise_url(row.get("Source URL", ""))
        display_name = str(row.get("Display name", "")).strip()
        issues = []
        if not source_url:
            issues.append("Missing or invalid source URL")
        if not display_name:
            issues.append("Missing display name")
        if source_url and source_url in seen_urls:
            issues.append("Duplicate source URL in this workbook")
        if source_url:
            seen_urls.add(source_url)
        checks.append({
            "Excel row": excel_row,
            "Display name": display_name,
            "Source URL": source_url or str(row.get("Source URL", "")),
            "Validation": "Ready" if not issues else "; ".join(issues),
        })
    return pd.DataFrame(checks)


def render_import_centre():
    st.divider()
    st.header("NairobiSpot Import Centre")
    st.caption(
        "Option C: import listings for admin review, then let genuine owners claim "
        "their existing listings through NairobiSpot's verified ownership process."
    )
    st.info(
        "Imported profiles are created as UNPUBLISHED and UNCLAIMED. This tool does "
        "not create login accounts, invent credentials, mark profiles verified, or "
        "publish listings. Owners create their own accounts and request a profile claim."
    )

    endpoint = st.text_input(
        "NairobiSpot import API endpoint",
        value=_secret("NAIROBISPOT_IMPORT_URL", DEFAULT_IMPORT_ENDPOINT),
        help="Must be an HTTPS, administrator-only endpoint on nairobispot.com.",
    )
    api_token = _secret("NAIROBISPOT_IMPORT_TOKEN")
    if not api_token:
        st.warning(
            "Import is not connected yet. Configure NAIROBISPOT_IMPORT_TOKEN "
            "in Streamlit secrets/environment after the matching secure API has "
            "been deployed on NairobiSpot."
        )

    uploaded = st.file_uploader(
        "Upload scraper Excel workbook",
        type=["xlsx"],
        key="nairobispot_import_workbook",
        help="Use the Excel report, not the CSV, so the Profiles and Photos worksheets are retained.",
    )
    if uploaded is None:
        st.caption("Upload an .xlsx workbook to validate and preview it before import.")
        return

    try:
        frame, sheet_names = _inspect_workbook(uploaded)
        validation = _validate_rows(frame)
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
    st.subheader("Import preview")
    visible_columns = [c for c in PREVIEW_COLUMNS if c in frame.columns]
    st.dataframe(frame[visible_columns], use_container_width=True, hide_index=True)
    st.subheader("Validation")
    st.dataframe(validation, use_container_width=True, hide_index=True)

    st.markdown("**Option C import rules**")
    st.markdown(
        "- New records are created as unpublished, unclaimed and unverified.\n"
        "- The NairobiSpot server must check for existing records before inserting anything.\n"
        "- Images in both the Profiles and Photos worksheets are passed in the original workbook for server-side storage processing.\n"
        "- An owner must register/login themselves, verify contact ownership and request a claim. Admin approval links that account to the existing listing.\n"
        "- No account is created for a person merely because their details appear in a workbook."
    )

    authority = st.checkbox(
        "I confirm I am authorised to submit this workbook and have the necessary rights, permissions and consent to process the included information."
    )
    confirm_unpublished = st.checkbox(
        "I understand that imported profiles will remain unpublished, unclaimed and unverified until separately reviewed."
    )
    can_submit = bool(
        api_token and endpoint.startswith("https://") and
        urlparse(endpoint).hostname == "nairobispot.com" and
        ready_count > 0 and issue_count == 0 and authority and confirm_unpublished
    )
    if st.button("Validate and import to NairobiSpot", type="primary", disabled=not can_submit):
        uploaded.seek(0)
        workbook_bytes = uploaded.getvalue()
        checksum = hashlib.sha256(workbook_bytes).hexdigest()
        headers = {
            "Authorization": f"Bearer {api_token}",
            "Idempotency-Key": checksum,
            "X-Import-Mode": "admin-managed-unclaimed",
        }
        files = {
            "workbook": (
                uploaded.name or "nairobispot_import.xlsx",
                workbook_bytes,
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        }
        with st.spinner("Sending workbook securely to NairobiSpot for server-side validation..."):
            try:
                response = requests.post(
                    endpoint,
                    headers=headers,
                    files=files,
                    data={
                        "publish": "false",
                        "claimed": "false",
                        "verified": "false",
                        "create_auth_accounts": "false",
                        "allow_owner_claims": "true",
                    },
                    timeout=(15, 180),
                )
                if response.status_code in (401, 403):
                    st.error("NairobiSpot rejected the import credentials or administrator permission.")
                elif response.status_code == 404:
                    st.error(
                        "The NairobiSpot import API is not deployed yet. The scraper-side "
                        "Import Centre is ready, but the matching protected endpoint must "
                        "be implemented in the NairobiSpot Next.js application before live imports."
                    )
                else:
                    response.raise_for_status()
                    try:
                        result = response.json()
                    except ValueError:
                        result = {"message": response.text[:2000]}
                    st.success("NairobiSpot accepted the import request.")
                    st.json(result)
                    st.caption(
                        "Use the returned import ID/status to review the server-side import log. "
                        "A repeated upload with the same workbook checksum is idempotency-keyed."
                    )
            except requests.RequestException as exc:
                st.error(f"Import request failed: {exc}")
    if not api_token:
        st.caption("Configure the API token only after the server-side endpoint is ready; never paste a Supabase service-role key here.")
    elif issue_count:
        st.caption("Fix validation issues in the workbook and upload the corrected Excel file.")
