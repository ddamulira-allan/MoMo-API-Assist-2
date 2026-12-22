import os
import re
import httpx
from dotenv import load_dotenv
from .errors import ERROR_CATALOGUE, create_ticket
from .momo_client import MoMoClient, MoMoError
from .prompts import load_knowledge

load_dotenv()
gemini_api_key = os.getenv("GEMINI_API_KEY")
gemini_model = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
gemini_base_url = os.getenv(
    "GEMINI_BASE_URL",
    "https://generativelanguage.googleapis.com/v1beta",
).rstrip("/")
client = (
    httpx.AsyncClient(
        base_url=gemini_base_url,
        headers={"x-goog-api-key": gemini_api_key},
        timeout=30,
    )
    if gemini_api_key
    else None
)
momo = MoMoClient()

TOOLS = [
    {"type": "function", "function": {
        "name": "momo_get_transaction_status",
        "description": "Get live status of a Request to Pay, Transfer, or Refund.",
        "parameters": {"type": "object", "properties": {
            "kind": {"type": "string", "enum": ["request_to_pay", "transfer", "refund"]},
            "reference_id": {"type": "string"},
        }, "required": ["kind", "reference_id"]}}},
    {"type": "function", "function": {
        "name": "momo_check_account_active",
        "description": "Check whether an MSISDN is an active MoMo wallet.",
        "parameters": {"type": "object", "properties": {
            "msisdn": {"type": "string"}}, "required": ["msisdn"]}}},
    {"type": "function", "function": {
        "name": "momo_get_basic_userinfo",
        "description": "Get basic MoMo profile for an MSISDN.",
        "parameters": {"type": "object", "properties": {
            "msisdn": {"type": "string"}}, "required": ["msisdn"]}}},
    {"type": "function", "function": {
        "name": "momo_get_balance",
        "description": "Get merchant wallet balance.",
        "parameters": {"type": "object", "properties": {
            "wallet": {"type": "string", "enum": ["collection", "disbursement"]}},
            "required": ["wallet"]}}},
    {"type": "function", "function": {
        "name": "momo_lookup_error_code",
        "description": "Look up a MoMo error code.",
        "parameters": {"type": "object", "properties": {
            "code": {"type": "string"}}, "required": ["code"]}}},
    {"type": "function", "function": {
        "name": "create_support_ticket",
        "description": "Escalate to a human.",
        "parameters": {"type": "object", "properties": {
            "subject": {"type": "string"},
            "details": {"type": "string"},
            "severity": {"type": "string", "enum": ["low", "normal", "high"]}},
            "required": ["subject", "details"]}}},
]

NON_LIVE_TOOLS = {"momo_lookup_error_code", "create_support_ticket"}


def _available_tools() -> list[dict]:
    if momo.live_api_configured:
        return TOOLS
    return [
        tool for tool in TOOLS
        if tool["function"]["name"] in NON_LIVE_TOOLS
    ]


def _mask(msisdn: str) -> str:
    return msisdn[:4] + "****" + msisdn[-3:] if len(msisdn) > 8 else "****"


async def _run_tool(name: str, args: dict) -> dict:
    try:
        if name == "momo_get_transaction_status":
            fn = {"request_to_pay": momo.request_to_pay_status,
                  "transfer": momo.transfer_status,
                  "refund": momo.refund_status}[args["kind"]]
            return await fn(args["reference_id"])
        if name == "momo_check_account_active":
            msisdn = args["msisdn"]
            res = await momo.account_active(msisdn)
            return {"msisdn": _mask(msisdn), "result": res.get("result")}
        if name == "momo_get_basic_userinfo":
            msisdn = args["msisdn"]
            res = await momo.basic_userinfo(msisdn)
            return {"msisdn": _mask(msisdn),
                    **{k: res.get(k) for k in
                       ("name", "given_name", "family_name", "birthdate", "locale", "gender")}}
        if name == "momo_get_balance":
            return await momo.balance(args["wallet"])
        if name == "momo_lookup_error_code":
            code = args["code"].upper()
            desc, action = ERROR_CATALOGUE.get(code,
                ("Unknown error code.", "Verify the code from the API response."))
            return {"code": code, "description": desc, "action": action}
        if name == "create_support_ticket":
            return create_ticket(args["subject"], args["details"],
                                 args.get("severity", "normal"))
        return {"error": f"Unknown tool {name}"}
    except MoMoError as e:
        return {"error": e.code, "message": e.message, "http_status": e.http_status}
    except KeyError as e:
        return {"error": "BAD_ARGS", "message": f"Missing argument {e}"}
    except Exception as e:  # noqa: BLE001
        return {"error": "TOOL_FAILURE", "message": str(e)[:300]}


async def run_agent(history: list[dict]) -> str:
    if client is None:
        return _run_local_agent(history)

    tools = _available_tools()
    contents = []
    for message in history:
        role = "model" if message["role"] == "assistant" else "user"
        contents.append({"role": role, "parts": [{"text": message["content"]}]})

    declarations = [
        {
            "name": tool["function"]["name"],
            "description": tool["function"]["description"],
            "parameters": tool["function"]["parameters"],
        }
        for tool in tools
    ]
    payload = {
        "system_instruction": {"parts": [{"text": load_knowledge()}]},
        "contents": contents,
        "tools": [{"function_declarations": declarations}] if declarations else [],
        "toolConfig": {
            "functionCallingConfig": {"mode": "AUTO"},
        },
        "generationConfig": {"temperature": 0.2},
    }

    model_path = f"/models/{gemini_model}:generateContent"
    for _ in range(5):
        try:
            response = await client.post(model_path, json=payload)
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            detail = exc.response.text[:300]
            return f"The Gemini AI service returned an error (HTTP {exc.response.status_code}). {detail}"
        except httpx.RequestError as exc:
            return f"The Gemini AI service is unavailable: {str(exc)[:300]}"

        data = response.json()
        candidates = data.get("candidates") or []
        if not candidates:
            return "I couldn't produce an answer. Please rephrase or ask to escalate."

        model_content = candidates[0].get("content") or {}
        parts = model_content.get("parts") or []
        function_calls = [
            part["functionCall"]
            for part in parts
            if "functionCall" in part
        ]
        if not function_calls:
            text = "".join(
                part.get("text", "")
                for part in parts
                if "text" in part
            )
            return text or "I couldn't produce an answer. Please rephrase or ask to escalate."

        payload["contents"].append(model_content)
        function_response_parts = []
        for function_call in function_calls:
            name = function_call.get("name", "")
            args = function_call.get("args") or {}
            result = await _run_tool(name, args)
            function_response_parts.append({
                "functionResponse": {
                    "name": name,
                    "response": result,
                },
            })
        payload["contents"].append({
            "role": "user",
            "parts": function_response_parts,
        })
    return ("I wasn't able to resolve this automatically. Please say 'create a ticket' "
            "and I'll escalate it to the support team.")


def _run_local_agent(history: list[dict]) -> str:
    question = next(
        (message["content"] for message in reversed(history)
         if message["role"] == "user"),
        "",
    )
    normalized = question.upper()

    for code, (description, action) in ERROR_CATALOGUE.items():
        if re.search(rf"(?<![A-Z0-9_]){re.escape(code)}(?![A-Z0-9_])", normalized):
            return f"{code}: {description}\n\nRecommended action: {action}"

    lowered = question.lower()
    if any(phrase in lowered for phrase in ("create a ticket", "support ticket", "escalate")):
        ticket = create_ticket("Local support request", question)
        return (
            f"Created local ticket {ticket['ticket_id']}. It is stored only in this "
            "running app and has not been sent to a support team."
        )

    if any(term in lowered for term in (
        "transaction status", "request to pay status", "transfer status",
        "refund status", "check status", "balance", "account active", "userinfo",
    )):
        return (
            "I can't query live MoMo data in local mode. Configure GEMINI_API_KEY for "
            "AI-assisted tool routing and the required MoMo API credentials for live "
            "lookups. No request was sent to MoMo."
        )

    if any(term in lowered for term in ("sandbox", "authentication", "auth", "token", "apiuser")):
        return (
            "For sandbox integrations, use "
            "https://sandbox.momodeveloper.mtn.com with "
            "X-Target-Environment: sandbox. Provision an API user and API key, then "
            "request a token from /collection/token/ using Basic Auth. I'm in local "
            "mode, so this is a limited built-in answer rather than an AI-generated one."
        )

    return (
        "MoMo  API AI Assist is running in local mode because GEMINI_API_KEY is not set. "
        "I can look up known MoMo error codes and provide basic sandbox setup "
        "guidance, but I can't generate AI answers or query live MoMo data. "
        "Ask about a known error code, or configure the optional API keys for full functionality."
    )
