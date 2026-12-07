"""Google Drive integration: sign-in, Picker support, import and save-back.

Uses only the narrow ``drive.file`` scope: PlotPilot can open files the user
picks in the Google Picker and files it creates itself, never the whole Drive.
OAuth tokens are stored server-side (SQLite); the browser only receives a
short-lived access token so the Picker dialog can show the user's files.

Setup (see README): create a Google Cloud project, enable the Drive API and the
Google Picker API, configure the OAuth consent screen (testing mode with test
users), create a Web OAuth client and an API key, then set the environment
variables in Settings below.
"""
from __future__ import annotations

import io
import os
from dataclasses import dataclass

SCOPES = ["https://www.googleapis.com/auth/drive.file"]
SHEET_MIME = "application/vnd.google-apps.spreadsheet"
FOLDER_MIME = "application/vnd.google-apps.folder"
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
ALLOWED_MIME = {"text/csv", "text/plain", "text/tab-separated-values", XLSX_MIME, SHEET_MIME,
                "application/vnd.ms-excel", "application/octet-stream"}
APP_FOLDER = "PlotPilot"


class DriveError(RuntimeError):
    pass


@dataclass
class Settings:
    client_id: str | None = None
    client_secret: str | None = None
    api_key: str | None = None
    app_id: str | None = None  # Cloud project number, used by the Picker
    redirect_uri: str = "http://localhost:8000/api/auth/google/callback"
    frontend_url: str = "http://localhost:5173"

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(client_id=os.getenv("GOOGLE_CLIENT_ID"), client_secret=os.getenv("GOOGLE_CLIENT_SECRET"),
                   api_key=os.getenv("GOOGLE_API_KEY"), app_id=os.getenv("GOOGLE_APP_ID"),
                   redirect_uri=os.getenv("GOOGLE_REDIRECT_URI", cls.redirect_uri),
                   frontend_url=os.getenv("FRONTEND_URL", cls.frontend_url))

    @property
    def configured(self) -> bool:
        return bool(self.client_id and self.client_secret and self.api_key)

    def client_config(self) -> dict:
        return {"web": {"client_id": self.client_id, "client_secret": self.client_secret,
                        "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                        "token_uri": "https://oauth2.googleapis.com/token",
                        "redirect_uris": [self.redirect_uri]}}


def make_flow(settings: Settings, state: str | None = None, code_verifier: str | None = None):
    from google_auth_oauthlib.flow import Flow
    flow = Flow.from_client_config(settings.client_config(), scopes=SCOPES, state=state,
                                   redirect_uri=settings.redirect_uri)
    if code_verifier:
        flow.code_verifier = code_verifier
    return flow


def credentials_from_token(token: dict):
    from google.oauth2.credentials import Credentials
    return Credentials.from_authorized_user_info(token, SCOPES)


def fresh_credentials(token: dict):
    """Return (credentials, updated_token_dict), refreshing the access token if it expired."""
    from google.auth.transport.requests import Request
    creds = credentials_from_token(token)
    if not creds.valid and creds.refresh_token:
        creds.refresh(Request())
    import json
    return creds, json.loads(creds.to_json())


def build_service(creds):
    from googleapiclient.discovery import build
    return build("drive", "v3", credentials=creds, cache_discovery=False)


def download_file(service, file_id: str, max_bytes: int) -> tuple[bytes, str]:
    """Download a picked file. Google Sheets are exported as CSV. Returns (bytes, filename)."""
    from googleapiclient.http import MediaIoBaseDownload
    meta = service.files().get(fileId=file_id, fields="id,name,mimeType,size").execute()
    mime, name = meta.get("mimeType"), meta.get("name", "drive_file")
    if mime not in ALLOWED_MIME and not name.lower().endswith((".csv", ".tsv", ".txt", ".xlsx")):
        raise DriveError(f"'{name}' is not a CSV, Excel file or Google Sheet.")
    if meta.get("size") and int(meta["size"]) > max_bytes:
        raise DriveError(f"'{name}' is larger than the {max_bytes // (1024 * 1024)} MB limit.")
    if mime == SHEET_MIME:
        request = service.files().export_media(fileId=file_id, mimeType="text/csv")
        if not name.lower().endswith(".csv"):
            name += ".csv"
    else:
        request = service.files().get_media(fileId=file_id)
    buf = io.BytesIO()
    downloader = MediaIoBaseDownload(buf, request)
    done = False
    while not done:
        _, done = downloader.next_chunk()
        if buf.tell() > max_bytes:
            raise DriveError(f"'{name}' is larger than the {max_bytes // (1024 * 1024)} MB limit.")
    if mime == XLSX_MIME and not name.lower().endswith(".xlsx"):
        name += ".xlsx"
    return buf.getvalue(), name


def _app_folder(service) -> str:
    """Find or create the PlotPilot folder. With drive.file the app only sees folders it created."""
    q = f"name = '{APP_FOLDER}' and mimeType = '{FOLDER_MIME}' and trashed = false"
    found = service.files().list(q=q, fields="files(id,name)", spaces="drive").execute().get("files", [])
    if found:
        return found[0]["id"]
    folder = service.files().create(body={"name": APP_FOLDER, "mimeType": FOLDER_MIME}, fields="id").execute()
    return folder["id"]


def upload_files(service, files: list[tuple[str, bytes, str]]) -> list[dict]:
    """Save (name, bytes, mime) files into the PlotPilot folder. Returns created file metadata."""
    from googleapiclient.http import MediaIoBaseUpload
    folder = _app_folder(service)
    out = []
    for name, data, mime in files:
        media = MediaIoBaseUpload(io.BytesIO(data), mimetype=mime, resumable=False)
        meta = service.files().create(body={"name": name, "parents": [folder]}, media_body=media,
                                      fields="id,name,webViewLink").execute()
        out.append(meta)
    return out
