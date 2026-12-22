# MoMo-API-Assist
MoMo API AI Assist — an AI support agent for MTN MoMo Open APIs.

## Using the chat widget

The included web widget provides a browser-based chat interface for asking
questions about MTN MoMo Open APIs, including Collections, Disbursements,
Refunds, account validation, error codes, sandbox testing, and go-live
requirements.

### Start the application

1. Create a virtual environment and install dependencies:

   ```bash
   python -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   ```

2. Start the server:

   ```bash
   uvicorn app.main:app --reload
   ```

3. Open [http://localhost:8000](http://localhost:8000) in a browser.

The app starts without any API keys. Without `GEMINI_API_KEY`, it uses a limited
local mode that can look up built-in error codes and provide basic sandbox setup
guidance. Live MoMo API lookups are unavailable in that mode. To enable the full
AI assistant, set `GEMINI_API_KEY`; to enable live MoMo lookups, also configure
`MOMO_API_USER`, `MOMO_API_KEY`, `MOMO_COLLECTION_KEY`, and
`MOMO_DISBURSEMENT_KEY` in the environment. The MoMo credentials are only
required for live API operations. Without them, the assistant can still answer
general MoMo API questions using its provided guidance and model knowledge, but
cannot retrieve live account or transaction data. In a Render deployment, set
`GEMINI_API_KEY` as the service's secret environment variable; no MoMo keys are
needed for knowledge-based support.

For local development, copy `.env.example` to `.env` and add your Gemini API
key there. The `.env` file is gitignored; do not commit or share it. Restart
the app after setting the key.

The Gemini assistant's editable instructions and API guidance are in the
repository-root `knowledge.md` file. The app reads it for each Gemini-powered
chat request, so changes to that file take effect on the next request without
restarting the server.

Local support tickets are held in memory for the lifetime of the running process;
they are not delivered to an external support system.

### Chat with MoMo API AI Assist

- Type a question in the message box and press **Send** or **Enter**.
- Press **Shift+Enter** in the message box to add a new line.
- Keep the current conversation open to preserve its recent message history.
- Ask to create a support ticket when the agent cannot resolve an issue.

Example questions:

```text
How do I create a Request to Pay in the sandbox?
What does error code PAYER_NOT_FOUND mean?
Check the status of my transaction with reference ID 123e4567-e89b-12d3-a456-426614174000.
```

The widget sends the most recent 20 messages to the `/chat` API endpoint.
API requests are limited to 30 per minute per client IP. A network or service
error appears as a message in the conversation.
