import json
import os
from openai import AsyncOpenAI
from .errors import ERROR_CATALOGUE, create_ticket
from .momo_client import MoMoClient, MoMoError
from .prompts import SYSTEM_PROMPT

client = AsyncOpenAI(api_key=os.environ["OPENAI_API_KEY"])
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
    messages = [{"role": "system", "content": SYSTEM_PROMPT}, *history]
    for _ in range(5):
        resp = await client.chat.completions.create(
            model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
            messages=messages, tools=TOOLS, tool_choice="auto", temperature=0.2,
        )
        msg = resp.choices[0].message
        if not msg.tool_calls:
            return msg.content or "I couldn't produce an answer. Please rephrase or ask to escalate."
        messages.append({"role": "assistant", "content": msg.content,
                         "tool_calls": [
                             {"id": tc.id, "type": "function",
                              "function": {"name": tc.function.name,
                                           "arguments": tc.function.arguments}}
                             for tc in msg.tool_calls]})
        for tc in msg.tool_calls:
            try:
                args = json.loads(tc.function.arguments or "{}")
            except json.JSONDecodeError:
                args = {}
            result = await _run_tool(tc.function.name, args)
            messages.append({"role": "tool", "tool_call_id": tc.id,
                             "content": json.dumps(result)})
    return ("I wasn't able to resolve this automatically. Please say 'create a ticket' "
            "and I'll escalate it to the support team.")
