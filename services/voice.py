"""
Voice service.
"""

import asyncio
from services.conversation import conversation_service

from providers.elevenlabs import tts


class VoiceService:

    async def process_transcript(
        self,
        session_id: str,
        transcript: str,
        language: str = "auto",
    ) -> str:

        transcript = transcript.strip()

        if not transcript:
            return ""

        response = await asyncio.to_thread(
            conversation_service.chat,
            language=language,
            session_id=session_id,
            message=transcript,
        )

        if isinstance(response, list):
            response = response[0]["text"]

        return response

    def generate_speech(
        self,
        text: str,
        language: str = "auto",
    ) -> bytes:

        return tts.text_to_speech(text, language=language)


voice_service = VoiceService()
