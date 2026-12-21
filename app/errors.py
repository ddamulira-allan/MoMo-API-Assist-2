ERROR_CATALOGUE = {
    "NOT_ENOUGH_FUNDS": (
        "The payer does not have enough funds.",
        "Notify the payer of the total amount with fees before initiating the debit."
    ),
    "PAYER_NOT_FOUND": (
        "Payer does not exist.",
        "Use Account Check (/accountholder/msisdn/{msisdn}/active) before debiting."
    ),
    "TRANSACTION_NOT_FOUND": (
        "The transaction could not be found.",
        "Verify the X-Reference-Id and the environment queried."
    ),
    "PAYEE_NOT_ALLOWED_TO_RECEIVE": (
        "The payee is unable to receive funds.",
        "Payee wallet is not active. Request an alternative MoMo number."
    ),
    "SENDER_ACCOUNT_NOT_ACTIVE": (
        "The MoMo wallet used for the transfer has not been activated.",
        "Contact your account manager to activate the wallet."
    ),
    "COULD_NOT_PERFORM_TRANSACTION": (
        "Transaction not completed (e.g. 5-minute approval window expired).",
        "Retry after confirming no prior success."
    ),
    "PAYER_LIMIT_REACHED": (
        "The payer's wallet limit has been breached.",
        "Reduce the debit amount or use another MoMo wallet."
    ),
    "PAYEE_LIMIT_REACHED": (
        "The payee's wallet limit has been breached.",
        "Reduce the transfer amount or use another MoMo wallet."
    ),
    "RESOURCE_ALREADY_EXIST": (
        "Duplicate X-Reference-Id.",
        "Generate a unique UUID v4 per financial POST."
    ),
    "PAYEE_NOT_FOUND": (
        "Payee is not active (e.g. business account blocked).",
        "Check payee account status or use another account."
    ),
    "VALIDATION_ERROR": (
        "Request failed validation.",
        "Check types, decimals, field lengths, currency, and message lengths (<=128 chars)."
    ),
    "INVALID_CURRENCY": (
        "Currency not supported for this environment.",
        "Sandbox uses EUR; production uses local currency."
    ),
}

TICKETS: list[dict] = []

def create_ticket(subject: str, details: str, severity: str = "normal") -> dict:
    tid = f"SUP-{len(TICKETS) + 1:05d}"
    TICKETS.append({"id": tid, "subject": subject, "details": details, "severity": severity})
    return {"ticket_id": tid, "status": "created"}
