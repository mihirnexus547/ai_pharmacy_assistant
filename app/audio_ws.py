from app.access import customer_owner, same_origin, limit

"""
WebSocket endpoint for browser voice chat.
"""

import asyncio
import time

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from providers.deepgram import DeepgramClient
from services.logger import logger
from services.voice import voice_service
from services.languages import Language

router = APIRouter()


@router.websocket("/ws/audio")
async def websocket_audio(
    websocket: WebSocket, session_id: str = "browser", language: Language = "auto"
):

    try:
        if not same_origin(websocket):
            raise ValueError()
        owner = await asyncio.to_thread(customer_owner, websocket)
        limit(("socket", owner), 20)
    except Exception:
        await websocket.close(code=1008)
        return
    await websocket.accept()

    session_id = owner

    dg = DeepgramClient()
    await dg.connect(language=language)

    async def transcript_worker():
        accumulated_transcript = []
        speech_start_time = None
        while True:
            try:
                message = await dg.get_message()
                if "channel" not in message:
                    continue

                alternatives = message["channel"]["alternatives"]
                if not alternatives:
                    continue

                transcript = alternatives[0]["transcript"]
                is_final = message.get("is_final", False)
                speech_final = message.get("speech_final", False)

                if transcript and speech_start_time is None:
                    speech_start_time = time.perf_counter()

                # Append finalized fragments
                if transcript and is_final:
                    accumulated_transcript.append(transcript)

                # If Deepgram signals silence/endpointing is reached
                if speech_final:
                    stt_end_time = time.perf_counter()
                    if speech_start_time is not None:
                        stt_ms = (stt_end_time - speech_start_time) * 1000
                        logger.info(
                            f"[{session_id}] [Latency] STT Turn (First Speech -> Final): {stt_ms:.2f} ms"
                        )
                        speech_start_time = None

                    full_transcript = " ".join(accumulated_transcript).strip()
                    accumulated_transcript = []  # Reset for next sentence

                    if not full_transcript:
                        continue

                    await asyncio.to_thread(customer_owner, websocket)
                    limit(("turn", owner), 30)
                    # User finished speaking -> measure LLM + Tools
                    llm_start = time.perf_counter()
                    response = await voice_service.process_transcript(
                        session_id=session_id,
                        transcript=full_transcript,
                        language=language,
                    )
                    llm_ms = (time.perf_counter() - llm_start) * 1000
                    logger.info(
                        f"[{session_id}] [Latency] Voice Agent (LLM + Tools) took: {llm_ms:.2f} ms"
                    )

                    if not response:
                        continue

                    # Send assistant text
                    await websocket.send_json(
                        {
                            "type": "assistant",
                            "text": response,
                            "transcript": full_transcript,
                        }
                    )

                    # Generate ONE MP3 -> measure TTS
                    tts_start = time.perf_counter()
                    try:
                        audio = await asyncio.to_thread(
                            voice_service.generate_speech, response, language
                        )
                    except Exception as tts_err:
                        logger.error(
                            f"[{session_id}] TTS synthesis failed: {type(tts_err).__name__}"
                        )
                        continue
                    tts_ms = (time.perf_counter() - tts_start) * 1000
                    logger.info(
                        f"[{session_id}] [Latency] TTS Synthesis (ElevenLabs) took: {tts_ms:.2f} ms"
                    )

                    print(
                        "Generated audio:",
                        len(audio),
                        "bytes",
                    )

                    # Send ONE MP3
                    await websocket.send_bytes(audio)
                    e2e_ms = (time.perf_counter() - stt_end_time) * 1000
                    logger.info(
                        f"[{session_id}] [Latency] Browser Voice E2E (Final -> Audio Sent): {e2e_ms:.2f} ms"
                    )
                    continue

                # Send intermediate preview to browser
                preview_parts = list(accumulated_transcript)
                if transcript and not is_final:
                    preview_parts.append(transcript)
                preview_text = " ".join(preview_parts).strip()
                if preview_text:
                    await websocket.send_json(
                        {
                            "type": "transcript",
                            "text": preview_text,
                        }
                    )

            except Exception as e:
                logger.warning("Audio stream closed (%s)", type(e).__name__)
                try:
                    await websocket.close()
                except Exception:
                    pass
                break

    worker = asyncio.create_task(transcript_worker())

    try:

        while True:

            audio = await websocket.receive_bytes()

            await dg.send_audio(audio)

    except WebSocketDisconnect:

        print("Browser disconnected")

    finally:

        worker.cancel()

        await dg.close()
