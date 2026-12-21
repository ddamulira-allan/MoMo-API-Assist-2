# MoMo-API-Assist
MoMo Assist — an AI support agent for MTN MoMo Open APIs.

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

2. Copy `.env.example` to `.env` and add the required OpenAI and MoMo credentials.

3. Start the server:

   ```bash
   uvicorn app.main:app --reload
   ```

4. Open [http://localhost:8000](http://localhost:8000) in a browser.

### Chat with MoMo Assist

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
