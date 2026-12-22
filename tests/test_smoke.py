import asyncio

import pytest
from fastapi.testclient import TestClient
from app.errors import ERROR_CATALOGUE, TICKETS, create_ticket
from app import agent
from app import google_sheets
from app import main
from app import prompts
from app.google_sheets import _redact_sensitive_values
from app.momo_client import MoMoClient, MoMoError
from app.main import app

client = TestClient(app)

def test_health():
    r = client.get("/health")
    assert r.status_code == 200 and r.json() == {"status": "ok"}

def test_chat_requires_user_last():
    r = client.post("/chat", json={"messages": []})
    assert r.status_code == 400

def test_chat_rejects_bad_role():
    r = client.post("/chat", json={"messages": [{"role":"system","content":"hi"}]})
    assert r.status_code == 422

def test_error_catalogue_complete():
    for code in ("NOT_ENOUGH_FUNDS","PAYER_NOT_FOUND","TRANSACTION_NOT_FOUND",
                 "PAYEE_NOT_ALLOWED_TO_RECEIVE","SENDER_ACCOUNT_NOT_ACTIVE",
                 "COULD_NOT_PERFORM_TRANSACTION","PAYER_LIMIT_REACHED",
                 "PAYEE_LIMIT_REACHED","RESOURCE_ALREADY_EXIST",
                 "PAYEE_NOT_FOUND","VALIDATION_ERROR"):
        assert code in ERROR_CATALOGUE
        d, a = ERROR_CATALOGUE[code]
        assert d and a

def test_create_ticket():
    before = len(TICKETS)
    t = create_ticket("test", "details", "high")
    assert t["status"] == "created" and t["ticket_id"].startswith("SUP-")
    assert len(TICKETS) == before + 1

def test_chat_works_without_gemini_key(monkeypatch):
    monkeypatch.setattr(agent, "client", None)
    r = client.post("/chat", json={"messages": [
        {"role": "user", "content": "What does PAYER_NOT_FOUND mean?"}
    ]})
    assert r.status_code == 200
    assert "Payer does not exist." in r.json()["reply"]

def test_chat_saves_only_opted_in_latest_question(monkeypatch):
    saved = []

    async def fake_run_agent(_history):
        return "Latest answer"

    async def fake_save(question, answer):
        saved.append((question, answer))

    monkeypatch.setattr(main, "run_agent", fake_run_agent)
    monkeypatch.setattr(main, "save_qa_to_google_sheet", fake_save)
    r = client.post("/chat", json={
        "save_to_drive": True,
        "messages": [
            {"role": "user", "content": "Earlier question"},
            {"role": "assistant", "content": "Earlier answer"},
            {"role": "user", "content": "Latest question"},
        ],
    })

    assert r.status_code == 200
    assert r.json()["reply"] == "Latest answer"
    assert r.json()["saved"] is True
    assert saved == [("Latest question", "Latest answer")]

def test_chat_does_not_save_without_opt_in(monkeypatch):
    async def fake_run_agent(_history):
        return "Answer"

    async def fail_if_saved(_question, _answer):
        raise AssertionError("Q&A should not be saved without opt-in")

    monkeypatch.setattr(main, "run_agent", fake_run_agent)
    monkeypatch.setattr(main, "save_qa_to_google_sheet", fail_if_saved)
    r = client.post("/chat", json={
        "messages": [{"role": "user", "content": "Question"}],
    })

    assert r.status_code == 200
    assert r.json()["saved"] is False
    assert r.json()["save_error"] is None

def test_chat_keeps_reply_when_google_sheets_save_fails(monkeypatch):
    async def fake_run_agent(_history):
        return "Answer"

    async def fail_save(question, answer):
        raise main.GoogleSheetsError("not configured")

    monkeypatch.setattr(main, "run_agent", fake_run_agent)
    monkeypatch.setattr(main, "save_qa_to_google_sheet", fail_save)
    r = client.post("/chat", json={
        "save_to_drive": True,
        "messages": [{"role": "user", "content": "Question"}],
    })

    assert r.status_code == 200
    assert r.json()["reply"] == "Answer"
    assert r.json()["saved"] is False
    assert "could not be saved" in r.json()["save_error"]

def test_google_sheets_redacts_phone_numbers_and_uuid_references():
    text = "Call +256 772 123 456 using reference 123e4567-e89b-12d3-a456-426614174000"

    redacted = _redact_sensitive_values(text)

    assert "[redacted phone number]" in redacted
    assert "[redacted reference]" in redacted

def test_google_sheets_appends_redacted_qa(monkeypatch):
    from google.oauth2.service_account import Credentials

    captured = {}

    class FakeCredentials:
        token = "test-token"

        def refresh(self, _request):
            pass

    class FakeResponse:
        def raise_for_status(self):
            pass

    class FakeHttpClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, _exc_type, _exc, _traceback):
            pass

        async def post(self, url, **kwargs):
            captured["url"] = url
            captured.update(kwargs)
            return FakeResponse()

    monkeypatch.setenv("GOOGLE_SHEETS_SPREADSHEET_ID", "spreadsheet-id")
    monkeypatch.setenv("GOOGLE_SERVICE_ACCOUNT_JSON", '{"type":"service_account"}')
    monkeypatch.setattr(
        Credentials,
        "from_service_account_info",
        lambda _info, **_kwargs: FakeCredentials(),
    )
    monkeypatch.setattr(
        google_sheets.httpx,
        "AsyncClient",
        lambda **_kwargs: FakeHttpClient(),
    )

    asyncio.run(google_sheets.save_qa_to_google_sheet(
        "Call +256 772 123 456",
        "Reference 123e4567-e89b-12d3-a456-426614174000",
    ))

    assert captured["url"].endswith(":append")
    assert captured["params"] == {
        "valueInputOption": "RAW",
        "insertDataOption": "INSERT_ROWS",
    }
    assert captured["headers"]["Authorization"] == "Bearer test-token"
    timestamp, question, answer = captured["json"]["values"][0]
    assert timestamp.endswith("+00:00")
    assert question == "Call [redacted phone number]"
    assert answer == "Reference [redacted reference]"

def test_google_sheets_creates_log_in_configured_drive_folder(monkeypatch):
    from google.oauth2.service_account import Credentials

    captured = {"requests": []}

    class FakeCredentials:
        token = "test-token"

        def refresh(self, _request):
            pass

    class FakeResponse:
        def __init__(self, data):
            self.data = data

        def raise_for_status(self):
            pass

        def json(self):
            return self.data

    class FakeHttpClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, _exc_type, _exc, _traceback):
            pass

        async def get(self, url, **kwargs):
            captured["requests"].append(("get", url, kwargs))
            return FakeResponse({"files": []})

        async def post(self, url, **kwargs):
            captured["requests"].append(("post", url, kwargs))
            if url.endswith("/drive/v3/files"):
                return FakeResponse({"id": "created-sheet-id"})
            return FakeResponse({})

    monkeypatch.delenv("GOOGLE_SHEETS_SPREADSHEET_ID", raising=False)
    monkeypatch.setenv("GOOGLE_DRIVE_FOLDER_ID", "provided-folder-id")
    monkeypatch.setenv("GOOGLE_SERVICE_ACCOUNT_JSON", '{"type":"service_account"}')
    monkeypatch.setattr(
        Credentials,
        "from_service_account_info",
        lambda _info, **_kwargs: FakeCredentials(),
    )
    monkeypatch.setattr(
        google_sheets.httpx,
        "AsyncClient",
        lambda **_kwargs: FakeHttpClient(),
    )

    asyncio.run(google_sheets.save_qa_to_google_sheet("Question", "Answer"))

    get_request, create_request, append_request = captured["requests"]
    assert get_request[0] == "get"
    assert "provided-folder-id" in get_request[2]["params"]["q"]
    assert get_request[2]["params"]["includeItemsFromAllDrives"] is True
    assert get_request[2]["params"]["supportsAllDrives"] is True
    assert create_request[0] == "post"
    assert create_request[2]["params"]["supportsAllDrives"] is True
    assert create_request[2]["json"]["parents"] == ["provided-folder-id"]
    assert create_request[2]["json"]["name"] == "MoMo API Q&A Log"
    assert append_request[1].endswith("/created-sheet-id/values/Sheet1%21A%3AC:append")
    assert append_request[2]["json"]["values"][0] == [
        "Timestamp", "Question", "Answer"
    ]
    assert append_request[2]["json"]["values"][1][1:] == ["Question", "Answer"]

def test_google_sheets_creates_fallback_log_when_configured_sheet_is_missing(monkeypatch):
    from google.oauth2.service_account import Credentials

    captured = {"requests": [], "scopes": []}

    class FakeCredentials:
        token = "test-token"

        def refresh(self, _request):
            pass

    class FakeResponse:
        def __init__(self, data=None):
            self.data = data or {}

        def raise_for_status(self):
            pass

        def json(self):
            return self.data

    class FakeHttpClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, _exc_type, _exc, _traceback):
            pass

        async def get(self, url, **kwargs):
            captured["requests"].append(("get", url, kwargs))
            return FakeResponse({"files": []})

        async def post(self, url, **kwargs):
            captured["requests"].append(("post", url, kwargs))
            if url.endswith("/missing-sheet-id/values/Sheet1%21A%3AC:append"):
                request = google_sheets.httpx.Request("POST", url)
                response = google_sheets.httpx.Response(404, request=request)
                raise google_sheets.httpx.HTTPStatusError(
                    "Spreadsheet not found", request=request, response=response
                )
            if url.endswith("/drive/v3/files"):
                return FakeResponse({"id": "fallback-sheet-id"})
            return FakeResponse()

    def fake_credentials_from_info(_info, **kwargs):
        captured["scopes"] = kwargs["scopes"]
        return FakeCredentials()

    monkeypatch.setenv("GOOGLE_SHEETS_SPREADSHEET_ID", "missing-sheet-id")
    monkeypatch.setenv("GOOGLE_DRIVE_FOLDER_ID", "provided-folder-id")
    monkeypatch.setenv("GOOGLE_SERVICE_ACCOUNT_JSON", '{"type":"service_account"}')
    monkeypatch.setattr(
        Credentials,
        "from_service_account_info",
        fake_credentials_from_info,
    )
    monkeypatch.setattr(
        google_sheets.httpx,
        "AsyncClient",
        lambda **_kwargs: FakeHttpClient(),
    )

    asyncio.run(google_sheets.save_qa_to_google_sheet("Question", "Answer"))

    assert google_sheets._DRIVE_SCOPE in captured["scopes"]
    requests = captured["requests"]
    assert requests[0][0] == "post"
    assert requests[1][0] == "get"
    assert requests[2][0] == "post"
    assert requests[2][2]["json"]["parents"] == ["provided-folder-id"]
    assert requests[3][1].endswith(
        "/fallback-sheet-id/values/Sheet1%21A%3AC:append"
    )
    assert requests[3][2]["json"]["values"][0] == [
        "Timestamp", "Question", "Answer"
    ]
    assert requests[3][2]["json"]["values"][1][1:] == ["Question", "Answer"]

def test_google_sheets_does_not_fallback_on_forbidden_response(monkeypatch):
    from google.oauth2.service_account import Credentials

    requests = []

    class FakeCredentials:
        token = "test-token"

        def refresh(self, _request):
            pass

    class FakeHttpClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, _exc_type, _exc, _traceback):
            pass

        async def post(self, url, **_kwargs):
            requests.append(url)
            request = google_sheets.httpx.Request("POST", url)
            response = google_sheets.httpx.Response(
                403,
                request=request,
                json={
                    "error": {
                        "status": "PERMISSION_DENIED",
                        "message": "Service account cannot create files in this folder",
                    }
                },
            )
            raise google_sheets.httpx.HTTPStatusError(
                "Forbidden", request=request, response=response
            )

    monkeypatch.setenv("GOOGLE_SHEETS_SPREADSHEET_ID", "spreadsheet-id")
    monkeypatch.setenv("GOOGLE_DRIVE_FOLDER_ID", "provided-folder-id")
    monkeypatch.setenv("GOOGLE_SERVICE_ACCOUNT_JSON", '{"type":"service_account"}')
    monkeypatch.setattr(
        Credentials,
        "from_service_account_info",
        lambda _info, **_kwargs: FakeCredentials(),
    )
    monkeypatch.setattr(
        google_sheets.httpx,
        "AsyncClient",
        lambda **_kwargs: FakeHttpClient(),
    )

    with pytest.raises(main.GoogleSheetsError) as exc_info:
        asyncio.run(google_sheets.save_qa_to_google_sheet("Question", "Answer"))

    assert "status='PERMISSION_DENIED'" in str(exc_info.value)
    assert "Service account cannot create files in this folder" in str(exc_info.value)
    assert len(requests) == 1
    assert requests[0].endswith(
        "/spreadsheet-id/values/Sheet1%21A%3AC:append"
    )

def test_chat_uses_latest_knowledge_without_restart(monkeypatch, tmp_path):
    knowledge_file = tmp_path / "knowledge.md"
    knowledge_file.write_text("First version", encoding="utf-8")
    monkeypatch.setattr(prompts, "KNOWLEDGE_FILE", knowledge_file)
    observed_knowledge = []

    class FakeResponse:
        def raise_for_status(self):
            pass

        def json(self):
            return {"candidates": [{"content": {"parts": [{"text": "ok"}]}}]}

    class FakeClient:
        async def post(self, path, json):
            observed_knowledge.append(
                json["system_instruction"]["parts"][0]["text"]
            )
            return FakeResponse()

    monkeypatch.setattr(agent, "client", FakeClient())
    history = [{"role": "user", "content": "Hello"}]

    assert asyncio.run(agent.run_agent(history)) == "ok"
    knowledge_file.write_text("Updated version", encoding="utf-8")
    assert asyncio.run(agent.run_agent(history)) == "ok"
    assert observed_knowledge == ["First version", "Updated version"]

def test_momo_client_reports_missing_credentials(monkeypatch):
    for name in (
        "MOMO_API_USER", "MOMO_API_KEY", "MOMO_COLLECTION_KEY",
        "MOMO_DISBURSEMENT_KEY",
    ):
        monkeypatch.delenv(name, raising=False)
    momo = MoMoClient()
    with pytest.raises(MoMoError, match="MOMO_NOT_CONFIGURED"):
        asyncio.run(momo.request_to_pay_status("reference-id"))

def test_unconfigured_momo_credentials_disable_live_tools(monkeypatch):
    monkeypatch.setattr(agent.momo, "api_user", None)
    monkeypatch.setattr(agent.momo, "api_key", None)
    monkeypatch.setattr(agent.momo, "collection_key", None)
    monkeypatch.setattr(agent.momo, "disbursement_key", None)
    tools = {tool["function"]["name"] for tool in agent._available_tools()}
    assert tools == {"momo_lookup_error_code", "create_support_ticket"}
