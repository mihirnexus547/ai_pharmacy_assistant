"""
ElevenLabs Text-to-Speech provider.
"""

import os

from dotenv import load_dotenv
from elevenlabs.client import ElevenLabs

load_dotenv()


class ElevenLabsProvider:

    def __init__(self):

        self.client = ElevenLabs(api_key=os.getenv("ELEVENLABS_API_KEY"))

        self.voice_id = os.getenv("ELEVENLABS_VOICE_ID")

    def text_to_speech(
        self,
        text: str,
        output_format: str = "mp3_44100_128",
        language: str = "auto",
    ) -> bytes:
        """
        Generate complete speech.
        """
        model_id = (
            "eleven_flash_v2_5"
            if language in ("en", "hi", "hinglish")
            else "eleven_v3"
        )
        language_code = language if language in ("en", "hi", "gu", "mr") else None

        try:
            audio = self.client.text_to_speech.convert(
                voice_id=self.voice_id,
                model_id=model_id,
                language_code=language_code,
                text=text,
                output_format=output_format,
            )
            return b"".join(audio)
        except Exception:
            if model_id != "eleven_v3" or language != "auto":
                raise
            audio = self.client.text_to_speech.convert(
                voice_id=self.voice_id,
                model_id="eleven_flash_v2_5",
                language_code=None,
                text=text,
                output_format=output_format,
            )
            return b"".join(audio)

    def stream_text_to_speech(
        self,
        text: str,
        output_format: str = "mp3_44100_128",
        language: str = "auto",
    ):
        """
        Stream speech chunks.
        """

        audio_stream = self.client.text_to_speech.convert(
            voice_id=self.voice_id,
            model_id=(
                "eleven_flash_v2_5"
                if language in ("en", "hi", "hinglish")
                else "eleven_v3"
            ),
            language_code=language if language in ("en", "hi", "gu", "mr") else None,
            text=text,
            output_format=output_format,
        )

        for chunk in audio_stream:

            if chunk:

                yield chunk


tts = ElevenLabsProvider()
