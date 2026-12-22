import asyncio

import pytest
from fastapi.testclient import TestClient
from app.errors import ERROR_CATALOGUE, TICKETS, create_ticket
from app import agent
from app import prompts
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
