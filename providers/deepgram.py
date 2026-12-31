"""
Deepgram Live Speech-to-Text Provider.
"""

from services.languages import speech_language
import asyncio
import json
import os

import websockets
from dotenv import load_dotenv

load_dotenv()

DEEPGRAM_API_KEY = os.getenv("DEEPGRAM_API_KEY")


class DeepgramClient:

    def __init__(self):

        self.websocket = None
        self.transcript_queue = asyncio.Queue()
        self._receive_task = None
        self._keepalive_task = None

    async def connect(self, encoding="linear16", sample_rate=16000, language="auto"):

        url = (
            f"wss://api.deepgram.com/v1/listen"
            f"?encoding={encoding}&model=nova-3&language={speech_language(language)}"
            f"&sample_rate={sample_rate}"
            f"&channels=1"
            f"&interim_results=true"
            f"&punctuate=true"
            f"&smart_format=true"
            f"&endpointing=500"
        )

        self.websocket = await websockets.connect(
            url,
            additional_headers={
                "Authorization": f"Token {DEEPGRAM_API_KEY}",
            },
        )

        self._receive_task = asyncio.create_task(self._receive_loop())
        self._keepalive_task = asyncio.create_task(self._keepalive_loop())

    async def send_audio(
        self,
        audio: bytes,
    ):

        if self.websocket:

            await self.websocket.send(audio)

    async def _keepalive_loop(self):
        """Send periodic KeepAlive messages so Deepgram does not drop idle connections."""
        keepalive = json.dumps({"type": "KeepAlive"})
        try:
            while self.websocket:
                await asyncio.sleep(5)
                if self.websocket:
                    await self.websocket.send(keepalive)
        except asyncio.CancelledError:
            pass
        except Exception:
            pass

    async def _receive_loop(self):
        try:
            async for message in self.websocket:
                data = json.loads(message)
                try:
                    if "channel" in data:
                        await self.transcript_queue.put(data)
                except Exception:
                    pass
        except asyncio.CancelledError:
            pass
        except Exception:
            pass
        finally:
            await self.transcript_queue.put(None)

    async def get_message(self):
        msg = await self.transcript_queue.get()
        if msg is None:
            raise Exception("Deepgram connection closed")
        return msg

    async def close(self):
        for task in (self._keepalive_task, self._receive_task):
            if task and not task.done():
                task.cancel()
        self._keepalive_task = None
        self._receive_task = None
        if self.websocket:
            try:
                await self.websocket.close()
            except Exception:
                pass
            self.websocket = None