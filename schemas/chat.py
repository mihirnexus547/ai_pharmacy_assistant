"""
Request and response schemas.
"""

from pydantic import BaseModel
from services.languages import Language


class ChatRequest(BaseModel):
    """
    Incoming chat request.
    """

    language: Language = "auto"
    session_id: str
    message: str


class ChatResponse(BaseModel):
    """
    Outgoing chat response.
    """

    response: str