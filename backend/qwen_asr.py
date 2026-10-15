import base64
import logging
import os

from openai import OpenAI, OpenAIError

logger = logging.getLogger(__name__)


class QwenASRConfigurationError(RuntimeError):
    pass


class QwenASRError(RuntimeError):
    pass


def _provider_error_message(exc: OpenAIError) -> str:
    status_code = getattr(exc, "status_code", None)
    body = getattr(exc, "body", None)
    if isinstance(body, dict):
        error = body.get("error", body)
        if isinstance(error, dict):
            message = error.get("message") or error.get("code")
        else:
            message = error
    else:
        message = None

    if isinstance(message, str) and message.strip():
        detail = " ".join(message.split())[:400]
    elif status_code is not None:
        detail = "The provider did not include an error description."
    else:
        detail = f"Connection failed ({type(exc).__name__})."
    if status_code is not None:
        return f"HTTP {status_code}: {detail}"
    return detail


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
                            "type": "input_audio",
                            "input_audio": {
                                "data": f"data:audio/wav;base64,{audio_data}",
                            },
                        }
                    ],
                }
            ],
        )
        text = response.choices[0].message.content
    except OpenAIError as exc:
        detail = _provider_error_message(exc)
        logger.error("Qwen audio transcription failed: %s", detail)
        raise QwenASRError(
            f"Qwen3-ASR-Flash could not transcribe an audio clip. {detail}"
        ) from exc
    except (IndexError, AttributeError, TypeError) as exc:
        raise QwenASRError(
            "Qwen3-ASR-Flash returned an invalid audio transcription response."
        ) from exc

    if not isinstance(text, str) or not text.strip():
        raise QwenASRError("Qwen3-ASR-Flash returned empty transcription text.")
    return text.strip()
