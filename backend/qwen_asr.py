import base64
import logging
import os

from openai import OpenAI, OpenAIError

logger = logging.getLogger(__name__)


class QwenASRConfigurationError(RuntimeError):
    pass


class QwenASRError(RuntimeError):
    pass


def transcribe_qwen_audio(audio: bytes) -> str:
    api_key = os.getenv("DASHSCOPE_API_KEY")
    if not api_key:
        raise QwenASRConfigurationError(
            "DASHSCOPE_API_KEY is not set. Configure it before transcribing audio."
        )
    model = os.getenv("QWEN_ASR_MODEL", "qwen3-asr-flash").strip()
    if not model:
        raise QwenASRConfigurationError("QWEN_ASR_MODEL must not be empty.")
    if not audio:
        raise QwenASRError("The audio clip is empty and cannot be transcribed.")

    base_url = os.getenv("DASHSCOPE_BASE_URL") or (
        "https://dashscope.aliyuncs.com/compatible-mode/v1"
    )
    audio_data = base64.b64encode(audio).decode("ascii")
    try:
        client = OpenAI(api_key=api_key, base_url=base_url)
        response = client.chat.completions.create(
            model=model,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "audio_url",
                            "audio_url": {"url": f"data:audio/wav;base64,{audio_data}"},
                        }
                    ],
                }
            ],
        )
        text = response.choices[0].message.content
    except OpenAIError as exc:
        logger.error("Qwen audio transcription failed (%s).", type(exc).__name__)
        raise QwenASRError(
            "Qwen3-ASR-Flash could not transcribe an audio clip. "
            "Check DashScope service availability and API configuration."
        ) from exc
    except (IndexError, AttributeError, TypeError) as exc:
        raise QwenASRError(
            "Qwen3-ASR-Flash returned an invalid audio transcription response."
        ) from exc

    if not isinstance(text, str) or not text.strip():
        raise QwenASRError("Qwen3-ASR-Flash returned empty transcription text.")
    return text.strip()
