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

## Deploy to Render

The repository includes a Render Blueprint in `render.yaml`.

1. Push the project to a GitHub repository.
2. In Render, choose **New +** → **Blueprint**, connect the repository, and
   select the branch to deploy. Render reads `render.yaml` to create the
   `momo-assist` Python web service, install `requirements.txt`, start Gunicorn
   with Uvicorn workers, and configure `/health` as the health check.
3. Add the environment values requested by the Blueprint in the Render service's
   **Environment** settings. Set `GEMINI_API_KEY` to enable Gemini-powered
   answers. Without it, the app still starts but uses limited local mode.
4. Configure Google Sheets logging if it is needed (see
   [Optional Google Sheets Q&A logging](#optional-google-sheets-qa-logging)).
   The chat widget opts in to saving each question and reply, so without the
   Google configuration the reply is still returned but the UI reports that
   saving failed.
5. Add MoMo credentials only if live MoMo lookups are required. The Blueprint
   defaults to the sandbox; use the production URL, target environment, and
   credentials only when MTN has provisioned production access.
6. Wait for the service to become **Live**, then open its `onrender.com` URL to
   use the chat widget. Check the health endpoint at
   `https://<your-service>.onrender.com/health`; it should return
   `{"status":"ok"}`.

The Blueprint marks credentials as unsynchronized values so they can be
entered securely in Render rather than stored in this repository. Do not commit
secrets or paste them into logs or support requests. If the service is hosted
separately from a browser client, set `ALLOWED_ORIGINS` to the trusted
comma-separated origin(s) instead of `*`.

To smoke-test the deployed chat endpoint without triggering Google logging:

```bash
curl -X POST "https://<your-service>.onrender.com/chat" \
  -H "Content-Type: application/json" \
  -d '{"messages":[{"role":"user","content":"What does PAYER_NOT_FOUND mean?"}],"save_to_drive":false}'
```

The response includes the generated `reply`. Set `save_to_drive` to `true` only
when the Google Sheets integration is configured; this writes a row to the
configured spreadsheet.

The Gemini assistant's editable instructions and API guidance are in the
repository-root `knowledge.md` file. The app reads it for each Gemini-powered
chat request, so changes to that file take effect on the next request without
restarting the server.

Local support tickets are held in memory for the lifetime of the running process;
they are not delivered to an external support system.

### Optional Google Sheets Q&A logging

The browser chat automatically saves each latest question and its reply, plus
a UTC timestamp. Other API clients can opt in by sending
`"save_to_drive": true` with a `/chat` request. Phone numbers and UUID-formatted
references are redacted before saving. The browser indicates that chats are
logged; users should avoid including other personal or sensitive information.

To configure the integration:

1. Enable the Google Sheets API and Google Drive API in a Google Cloud project,
   then create a service account.
2. Share the Drive folder with the service account's `client_email`. For a
   **My Drive** folder, grant **Editor** access. For a **Shared Drive**, add the
   account as a member with a role that permits adding files, such as
   **Contributor** or **Content manager**. The app creates a `MoMo API Q&A Log`
   spreadsheet in this folder the first time an API client opts in; it reuses
   that spreadsheet afterward.
   The first saved row includes the `Timestamp`, `Question`, and `Answer`
   headers. Folder lookup and creation use the Google Drive API's full Drive
   scope, so limit the service account's Drive sharing to this folder.
3. Set `GOOGLE_DRIVE_FOLDER_ID` to the folder ID from its Drive URL. For the
   folder link provided for this project, the ID is
   `1YCKoELGG1j0lU-mDwuJbvO5NvrAzkKhw`. If deploying your own copy, replace
   this Blueprint default with a folder you control.
4. Set `GOOGLE_SERVICE_ACCOUNT_JSON` to the service account JSON as a
   deployment secret in Render (or in `.env` for local development). Never
   commit or share service account credentials.
5. Optionally set `GOOGLE_SHEETS_RANGE` if the tab or columns differ; the
   default is `Sheet1!A:C`. To use a Sheet you created yourself instead, set
   `GOOGLE_SHEETS_SPREADSHEET_ID`; it is used when available. If that spreadsheet
   is missing, the app looks for or creates `MoMo API Q&A Log` in the configured
   Drive folder instead.

The API reports when a save fails without discarding the AI reply; the browser
also displays a save-failure notice.
For a Google API `403`, check that the Drive API is enabled, the configured
folder is correct, and the service account has permission to create files
there. The server logs include Google's error status and message to help
identify the cause.
Saved entries are a review queue, not automatic model training: verify useful
answers, then add generalized, trusted guidance to `knowledge.md` to make it
available to the assistant.

### Chat with MoMo API AI Assist

- Type a question in the message box and press **Send** or **Enter**.
- Press **Shift+Enter** in the message box to add a new line.
- Assistant replies display Markdown headings, lists, emphasis, links, quotes,
  and code blocks as formatted content. Raw HTML in replies is displayed as
  text, not executed.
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
