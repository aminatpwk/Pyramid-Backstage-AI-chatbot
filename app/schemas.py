from pydantic import BaseModel
from typing import Optional


class ChatRequest(BaseModel):
    message: str
    session_id: Optional[str] = None   # to keep conversation history per user


class ChatResponse(BaseModel):
    reply: str
    detected_language: str
    session_id: str
