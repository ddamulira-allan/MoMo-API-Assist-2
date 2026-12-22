import asyncio
import json
import os
import re
from datetime import datetime, timezone
from urllib.parse import quote

import httpx


_UUID_PATTERN = re.compile(
    r"\b[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}\b"
)
_PHONE_PATTERN = re.compile(r"(?<!\w)\+?\d[\d ().-]{6,}\d(?!\w)")
_SHEETS_SCOPE = "https://www.googleapis.com/auth/spreadsheets"
_DRIVE_SCOPE = "https://www.googleapis.com/auth/drive"
_SHEET_NAME = "MoMo API Q&A Log"
_SHEET_MIME_TYPE = "application/vnd.google-apps.spreadsheet"
_sheet_creation_lock = asyncio.Lock()


class GoogleSheetsError(RuntimeError):
    pass


def _redact_sensitive_values(text: str) -> str:
    text = _UUID_PATTERN.sub("[redacted reference]", text)
    return _PHONE_PATTERN.sub("[redacted phone number]", text)


def _http_status_error_detail(exc: httpx.HTTPStatusError) -> str:
    parts = [f"HTTP {exc.response.status_code}"]
    try:
        payload = exc.response.json()
    except ValueError:
        payload = None

    error = payload.get("error") if isinstance(payload, dict) else None
    if isinstance(error, dict):
        status = error.get("status")
        message = error.get("message")
        if isinstance(status, str):
            parts.append(f"status={status[:100]!r}")
        if isinstance(message, str):
            parts.append(f"message={message[:500]!r}")
    return f" ({'; '.join(parts)})"


async def _find_or_create_sheet(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    folder_id: str,
) -> tuple[str, bool]:
    if not re.fullmatch(r"[A-Za-z0-9_-]+", folder_id):
        raise ValueError("Invalid Google Drive folder ID")

    response = await client.get(
        "https://www.googleapis.com/drive/v3/files",
        params={
            "q": (
                f"name = '{_SHEET_NAME}' and mimeType = '{_SHEET_MIME_TYPE}' "
                f"and '{folder_id}' in parents and trashed = false"
            ),
            "spaces": "drive",
            "pageSize": 1,
            "fields": "files(id,name)",
            "includeItemsFromAllDrives": True,
            "supportsAllDrives": True,
        },
        headers=headers,
    )
    response.raise_for_status()
    files = response.json().get("files") or []
    if files:
        return files[0]["id"], False

    response = await client.post(
        "https://www.googleapis.com/drive/v3/files",
        params={"fields": "id", "supportsAllDrives": True},
        headers=headers,
        json={
            "name": _SHEET_NAME,
            "mimeType": _SHEET_MIME_TYPE,
            "parents": [folder_id],
        },
    )
    response.raise_for_status()
    spreadsheet_id = response.json().get("id")
    if not spreadsheet_id:
        raise ValueError("Google Drive did not return the new spreadsheet ID")
    return spreadsheet_id, True


async def _append_qa(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    spreadsheet_id: str,
    sheet_range: str,
    question: str,
    answer: str,
    include_headers: bool,
) -> None:
    values = []
    if include_headers:
        values.append(["Timestamp", "Question", "Answer"])
    values.append([
        datetime.now(timezone.utc).isoformat(),
        _redact_sensitive_values(question),
        _redact_sensitive_values(answer),
    ])
    url = (
        "https://sheets.googleapis.com/v4/spreadsheets/"
        f"{quote(spreadsheet_id, safe='')}/values/"
        f"{quote(sheet_range, safe='')}:append"
    )
    response = await client.post(
        url,
        params={
            "valueInputOption": "RAW",
            "insertDataOption": "INSERT_ROWS",
        },
        headers=headers,
        json={"values": values},
    )
    response.raise_for_status()


async def save_qa_to_google_sheet(question: str, answer: str) -> None:
    spreadsheet_id = os.getenv("GOOGLE_SHEETS_SPREADSHEET_ID")
    folder_id = os.getenv("GOOGLE_DRIVE_FOLDER_ID")
    service_account_json = os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON")
    sheet_range = os.getenv("GOOGLE_SHEETS_RANGE", "Sheet1!A:C")
    if not (spreadsheet_id or folder_id) or not service_account_json:
        raise GoogleSheetsError("Google Sheets integration is not configured")

    try:
        from google.auth.exceptions import GoogleAuthError
        from google.auth.transport.requests import Request as GoogleAuthRequest
        from google.oauth2.service_account import Credentials
        import requests
    except ImportError as exc:
        raise GoogleSheetsError("Google Sheets dependencies are not installed") from exc

    try:
        credentials_info = json.loads(service_account_json)
        scopes = [_SHEETS_SCOPE]
        if not spreadsheet_id or folder_id:
            scopes.append(_DRIVE_SCOPE)
        credentials = Credentials.from_service_account_info(
            credentials_info,
            scopes=scopes,
        )
        await asyncio.to_thread(credentials.refresh, GoogleAuthRequest())
        headers = {"Authorization": f"Bearer {credentials.token}"}
        async with httpx.AsyncClient(timeout=15) as client:
            if spreadsheet_id:
                try:
                    await _append_qa(
                        client, headers, spreadsheet_id, sheet_range,
                        question, answer, include_headers=False,
                    )
                except httpx.HTTPStatusError as exc:
                    if exc.response.status_code != 404 or not folder_id:
                        raise
                    async with _sheet_creation_lock:
                        fallback_id, created = await _find_or_create_sheet(
                            client, headers, folder_id
                        )
                    await _append_qa(
                        client, headers, fallback_id, sheet_range,
                        question, answer, include_headers=created,
                    )
            else:
                async with _sheet_creation_lock:
                    spreadsheet_id, created = await _find_or_create_sheet(
                        client, headers, folder_id
                    )
                    await _append_qa(
                        client, headers, spreadsheet_id, sheet_range,
                        question, answer, include_headers=created,
                    )
    except (GoogleAuthError, requests.RequestException, httpx.HTTPError, ValueError) as exc:
        detail = (
            _http_status_error_detail(exc)
            if isinstance(exc, httpx.HTTPStatusError)
            else ""
        )
        raise GoogleSheetsError(
            f"Google Drive or Sheets write failed{detail}"
        ) from exc
