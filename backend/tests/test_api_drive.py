import json

import pytest
from fastapi.testclient import TestClient

from plotpilot import drive
from plotpilot.main import create_app

CSV = ("Order ID,Order Date,Ship Date,Region,Sales,Quantity\n" +
       "".join(f"O-{i},01/{1 + i % 28:02d}/2024,01/{1 + (i % 28):02d}/2024,{['East', 'West', 'east'][i % 3]},"
               f"{chr(34) + '$1,' + str(100 + i) + chr(34) if i % 10 == 0 else str(20 + i)},{'?' if i == 7 else str(1 + i % 5)}\n"
               for i in range(60)))


@pytest.fixture
def client(tmp_path):
    settings = drive.Settings(client_id="cid", client_secret="secret", api_key="key", app_id="123")
    return TestClient(create_app(tmp_path, settings))


def upload(client, text=CSV, name="orders.csv"):
    r = client.post("/api/datasets", files={"file": (name, text.encode(), "text/csv")})
    assert r.status_code == 200, r.text
    return r.json()


def test_modes_all_available_dashboard_default(client):
    modes = {m["id"]: m for m in client.get("/api/modes").json()}
    assert all(m["available"] for m in modes.values()) and modes["dashboard"]["default"]


def test_upload_profile_and_clean(client):
    up = upload(client)
    types = {p["name"]: p["semantic_type"] for p in up["profiles"]}
    assert types["Order Date"] == "datetime" and types["Sales"] == "numeric"
    ds = up["dataset"]["id"]
    rep = client.post(f"/api/datasets/{ds}/run", json={"mode": "clean"}).json()
    rules = {(s["category"], s["column"]) for s in rep["steps"]}
    assert ("formats", "Sales") in rules and ("labels", "Region") in rules and ("missing", "Quantity") in rules
    assert rep["summary"]["cells_filled"] == 1


def test_unknown_mode_rejected(client):
    ds = upload(client)["dataset"]["id"]
    r = client.post(f"/api/datasets/{ds}/run", json={"mode": "magic"})
    assert r.status_code == 400


def test_undo_redo_and_config_change(client):
    ds = upload(client)["dataset"]["id"]
    rep = client.post(f"/api/datasets/{ds}/run", json={"mode": "clean"}).json()
    key = next(s["key"] for s in rep["steps"] if s["category"] == "missing" and s["action"] == "fix")
    rep2 = client.patch(f"/api/datasets/{ds}/steps", json={"key": key, "enabled": False}).json()
    assert rep2["summary"]["cells_filled"] == 0
    assert key in rep2["config"]["disabled"]
    rep3 = client.patch(f"/api/datasets/{ds}/steps", json={"key": key, "enabled": True}).json()
    assert rep3["summary"]["cells_filled"] == 1
    rep4 = client.patch(f"/api/datasets/{ds}/config", json={"missing_methods": {"Quantity": "mean"}}).json()
    fill = next(s for s in rep4["steps"] if s["key"] == key)
    assert fill["rule"] == "mean"
    assert client.patch(f"/api/datasets/{ds}/config", json={"bogus": 1}).status_code == 400
    rep5 = client.post(f"/api/datasets/{ds}/reset").json()
    assert rep5["config"]["missing_methods"] == {}


def test_downloads(client):
    ds = upload(client)["dataset"]["id"]
    csv = client.get(f"/api/datasets/{ds}/download/cleaned.csv")
    assert csv.status_code == 200 and "2024-01-01" in csv.text and "$" not in csv.text
    rep = json.loads(client.get(f"/api/datasets/{ds}/download/report.json").text)
    assert rep["summary"]["rows_after"] == 60
    script = client.get(f"/api/datasets/{ds}/download/cleaning_script.py").text
    compile(script, "s.py", "exec")
    assert client.get(f"/api/datasets/{ds}/download/flags.csv").status_code == 200
    assert client.get(f"/api/datasets/{ds}/download/nope").status_code == 404


def test_datasets_are_private_to_a_session(client, tmp_path):
    ds = upload(client)["dataset"]["id"]
    other = TestClient(client.app)
    assert other.get(f"/api/datasets/{ds}").status_code == 404


def test_bad_file_rejected(client):
    r = client.post("/api/datasets", files={"file": ("x.pdf", b"%PDF", "application/pdf")})
    assert r.status_code == 400


# ---------- Google Drive (Google's API is replaced by a fake) ----------
class FakeRequest:
    def __init__(self, result):
        self.result = result

    def execute(self):
        return self.result


class FakeFiles:
    def __init__(self, files):
        self.files, self.created = files, []

    def get(self, fileId, fields=None):
        return FakeRequest(self.files[fileId]["meta"])

    def get_media(self, fileId):
        return ("media", fileId)

    def export_media(self, fileId, mimeType):
        assert mimeType == "text/csv"
        return ("export", fileId)

    def list(self, **kw):
        return FakeRequest({"files": [f for f in self.created if f["mimeType"] == drive.FOLDER_MIME]})

    def create(self, body, fields=None, media_body=None):
        meta = {"id": f"new{len(self.created)}", "name": body["name"], "mimeType": body.get("mimeType", "text/csv"),
                "webViewLink": "https://drive.google.com/x"}
        self.created.append(meta)
        return FakeRequest(meta)


class FakeService:
    def __init__(self, files):
        self._files = FakeFiles(files)

    def files(self):
        return self._files


class FakeDownloader:
    def __init__(self, buf, request):
        self.buf, self.request = buf, request

    def next_chunk(self):
        self.buf.write(DRIVE_CONTENT[self.request[1]])
        return None, True


DRIVE_CONTENT = {"sheet1": CSV.encode(), "csv1": CSV.encode()}


@pytest.fixture
def fake_drive(monkeypatch):
    files = {"sheet1": {"meta": {"id": "sheet1", "name": "Sales 2024", "mimeType": drive.SHEET_MIME}},
             "csv1": {"meta": {"id": "csv1", "name": "orders.csv", "mimeType": "text/csv", "size": "5000"}},
             "big": {"meta": {"id": "big", "name": "huge.csv", "mimeType": "text/csv", "size": str(10 ** 9)}},
             "pdf": {"meta": {"id": "pdf", "name": "paper.pdf", "mimeType": "application/pdf"}}}
    service = FakeService(files)

    class Creds:
        token = "short-lived-token"

    monkeypatch.setattr(drive, "fresh_credentials", lambda token: (Creds(), token))
    monkeypatch.setattr(drive, "build_service", lambda creds: service)
    import googleapiclient.http as gh
    monkeypatch.setattr(gh, "MediaIoBaseDownload", FakeDownloader)
    return service


def sign_in(client):
    client.get("/api/health")  # sets the session cookie
    sid = client.cookies.get("pp_session")
    client.app  # noqa: B018
    return sid


def test_drive_requires_sign_in(client):
    assert client.get("/api/drive/status").json() == {"configured": True, "signed_in": False}
    assert client.post("/api/drive/import", json={"file_id": "csv1"}).status_code == 401


def test_drive_login_redirects_to_google_with_drive_file_scope(client):
    r = client.get("/api/auth/google/login", follow_redirects=False)
    assert r.status_code == 307
    loc = r.headers["location"]
    assert loc.startswith("https://accounts.google.com/") and "drive.file" in loc and "access_type=offline" in loc


def _store_token(client, tmp_path):
    from plotpilot.storage import Store
    client.get("/api/health")
    Store(tmp_path).save_token(client.cookies.get("pp_session"), {"token": "t", "refresh_token": "r"})


def test_drive_import_sheet_and_csv(client, tmp_path, fake_drive):
    _store_token(client, tmp_path)
    assert client.get("/api/drive/status").json()["signed_in"]
    r = client.post("/api/drive/import", json={"file_id": "sheet1"})
    assert r.status_code == 200, r.text
    assert r.json()["dataset"]["name"] == "Sales 2024.csv" and r.json()["dataset"]["source"] == "google_drive"
    assert client.post("/api/drive/import", json={"file_id": "csv1"}).status_code == 200
    assert client.post("/api/drive/import", json={"file_id": "big"}).status_code == 400
    assert client.post("/api/drive/import", json={"file_id": "pdf"}).status_code == 400
    assert client.get("/api/drive/picker-token").json()["access_token"] == "short-lived-token"


def test_save_results_to_drive_creates_app_folder(client, tmp_path, fake_drive, monkeypatch):
    import googleapiclient.http as gh
    monkeypatch.setattr(gh, "MediaIoBaseUpload", lambda *a, **k: None)
    _store_token(client, tmp_path)
    ds = upload(client)["dataset"]["id"]
    saved = client.post(f"/api/datasets/{ds}/save-to-drive").json()["saved"]
    names = [f["name"] for f in saved]
    assert names == ["orders_cleaned.csv", "orders_cleaning_report.json"]
    created = fake_drive.files().created
    assert created[0]["mimeType"] == drive.FOLDER_MIME and created[0]["name"] == "PlotPilot"


def test_report_is_valid_json_for_real_world_data(client):
    """Regression: the WHO data produced NaN in the report, which is not valid JSON."""
    from pathlib import Path
    who = Path(__file__).resolve().parents[2] / "datasets" / "who.csv"
    if not who.exists():
        pytest.skip("datasets/who.csv not present")
    ds = upload(client, who.read_text(encoding="utf-8"), "who.csv")["dataset"]["id"]
    r = client.post(f"/api/datasets/{ds}/run", json={"mode": "clean"})
    assert r.status_code == 200
    json.dumps(r.json(), allow_nan=False)
    assert r.json()["time_series"]["group_column"] == "country"
