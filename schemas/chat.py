"""
Request and response schemas.
"""

from pydantic import BaseModel, Field
from services.languages import Language


class ChatRequest(BaseModel):
    """
    Incoming chat request.
    """

    language: Language = "auto"
    session_id: str = Field(default="current", max_length=100)
    message: str = Field(min_length=1, max_length=2000, pattern=r".*\S.*")


class ChatResponse(BaseModel):
    """
    Outgoing chat response.
    """

    response: str
