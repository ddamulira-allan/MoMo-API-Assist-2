import logging
import os
import time
from collections import defaultdict
from pathlib import Path
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from .agent import run_agent
from .google_sheets import GoogleSheetsError, save_qa_to_google_sheet

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("momo-assist")

app = FastAPI(title="MoMo API AI Assist", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv("ALLOWED_ORIGINS", "*").split(","),
    allow_methods=["POST", "GET"],
    allow_headers=["*"],
)


class Message(BaseModel):
    role: str = Field(pattern="^(user|assistant)$")
    content: str = Field(max_length=4000)


class ChatRequest(BaseModel):
    messages: list[Message] = Field(max_length=40)
    save_to_drive: bool = False


class ChatResponse(BaseModel):
    reply: str
    saved: bool = False
    save_error: str | None = None


_hits: dict[str, list[float]] = defaultdict(list)


def rate_ok(ip: str) -> bool:
    now = time.time()
    _hits[ip] = [t for t in _hits[ip] if now - t < 60]
    if len(_hits[ip]) >= 30:
        return False
    _hits[ip].append(now)
    return True


@app.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest, request: Request) -> ChatResponse:
    ip = request.client.host if request.client else "unknown"
    if not rate_ok(ip):
        raise HTTPException(429, "Too many requests. Please wait a minute.")
    history = [m.model_dump() for m in req.messages]
    if not history or history[-1]["role"] != "user":
        raise HTTPException(400, "Last message must be from the user.")
    reply = await run_agent(history)
    saved = False
    save_error = None
    if req.save_to_drive:
        try:
            await save_qa_to_google_sheet(history[-1]["content"], reply)
        except GoogleSheetsError:
            log.exception("Google Sheets save failed")
            save_error = (
                "The reply was generated, but could not be saved. "
                "Check the Google Sheets configuration and access."
            )
        else:
            saved = True
    log.info("chat ip=%s turns=%d reply_len=%d", ip, len(history), len(reply))
    return ChatResponse(reply=reply, saved=saved, save_error=save_error)


@app.get("/health")
async def health() -> dict:
    return {"status": "ok"}


_web_dir = Path(__file__).resolve().parent.parent / "web"
if _web_dir.is_dir():
    app.mount("/", StaticFiles(directory=str(_web_dir), html=True), name="web")
