import base64
import hashlib
import hmac
import json
import logging
import math
import os
import time
from pathlib import Path
from typing import Any, Callable

import requests

from backend.schemas import TranscriptSegment

logger = logging.getLogger(__name__)

LFASR_BASE_URL = "https://raasr.xfyun.cn/api"
SLICE_SIZE = 10 * 1024 * 1024
MAX_AUDIO_SIZE = 500 * 1024 * 1024
POLL_INTERVAL_SECONDS = 20
MAX_TRANSCRIPTION_SECONDS = 5 * 60 * 60
ProgressCallback = Callable[[int, str], None]


class LFASRConfigurationError(RuntimeError):
    pass


class LFASRError(RuntimeError):
    pass


def _signature(app_id: str, secret_key: str, timestamp: str) -> str:
    digest = hashlib.md5(f"{app_id}{timestamp}".encode("utf-8")).hexdigest()
    signature = hmac.new(
        secret_key.encode("utf-8"), digest.encode("utf-8"), hashlib.sha1
    ).digest()
    return base64.b64encode(signature).decode("ascii")


def _slice_id(index: int) -> str:
    if index < 0:
        raise ValueError("Slice index cannot be negative.")
    characters = ["a"] * 10
    for position in range(9, -1, -1):
        index, remainder = divmod(index, 26)
        characters[position] = chr(ord("a") + remainder)
    if index:
        raise ValueError("LFASR supports no more than 26^10 audio slices.")
    return "".join(characters)


def _decode_json(value: Any, description: str) -> Any:
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError as exc:
            raise LFASRError(f"讯飞 LFASR 返回了无法解析的{description}。") from exc
    return value


def _response_segments(response_data: Any) -> list[TranscriptSegment]:
    data = _decode_json(response_data, "转写结果")
    if isinstance(data, dict):
        if "orderResult" in data:
            data = _decode_json(data["orderResult"], "转写结果")
        elif "lattice" in data:
            data = data["lattice"]
    if not isinstance(data, list):
        raise LFASRError("讯飞 LFASR 返回的转写结果格式不受支持。")

    segments: list[TranscriptSegment] = []
    for item in data:
        if not isinstance(item, dict):
            raise LFASRError("讯飞 LFASR 返回了无效的转写片段。")
        text = item.get("onebest")
        if not isinstance(text, str):
            text = _text_from_json_1best(item.get("json_1best"))
        if not text or not text.strip():
            continue

        try:
            start = float(item["bg"]) / 1000
            end = float(item["ed"]) / 1000
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            raise LFASRError("讯飞 LFASR 转写结果缺少有效的毫秒时间戳。") from exc
        if not math.isfinite(start) or not math.isfinite(end) or start < 0 or end < start:
            raise LFASRError("讯飞 LFASR 返回了无效的转写时间戳。")

        speaker = item.get("speaker", 0)
        segments.append(
            TranscriptSegment(
                start=start,
                end=end,
                speaker_id=f"Speaker {speaker}",
                text=text.strip(),
            )
        )
    if not segments:
        raise LFASRError("讯飞 LFASR 没有返回包含文本的转写片段。")
    return sorted(segments, key=lambda segment: (segment.start, segment.end))


def _text_from_json_1best(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    parsed = _decode_json(value, "分句结果")
    if not isinstance(parsed, dict):
        return None
    state = parsed.get("st")
    if not isinstance(state, dict):
        return None
    result = state.get("rt")
    if not isinstance(result, list):
        return None
    words: list[str] = []
    for sentence in result:
        if not isinstance(sentence, dict) or not isinstance(sentence.get("ws"), list):
            continue
        for word in sentence["ws"]:
            if not isinstance(word, dict) or not isinstance(word.get("cw"), list):
                continue
            for candidate in word["cw"]:
                if isinstance(candidate, dict) and isinstance(candidate.get("w"), str):
                    words.append(candidate["w"])
    return "".join(words)


class XfyunLFASRClient:
    def __init__(self) -> None:
        self.app_id = os.getenv("XFYUN_APP_ID", "").strip()
        self.secret_key = os.getenv("XFYUN_API_SECRET", "").strip()
        self.base_url = os.getenv("XFYUN_LFASR_BASE_URL", LFASR_BASE_URL).rstrip("/")
        if not self.app_id or not self.secret_key:
            raise LFASRConfigurationError(
                "XFYUN_APP_ID and XFYUN_API_SECRET must be configured before transcribing audio."
            )
        if not self.base_url.startswith("https://"):
            raise LFASRConfigurationError("XFYUN_LFASR_BASE_URL must use HTTPS.")
        raw_speaker_number = os.getenv("XFYUN_SPEAKER_NUMBER", "2").strip()
        try:
            self.speaker_number = int(raw_speaker_number)
        except ValueError as exc:
            raise LFASRConfigurationError(
                "XFYUN_SPEAKER_NUMBER must be an integer from 0 to 10."
            ) from exc
        if not 0 <= self.speaker_number <= 10:
            raise LFASRConfigurationError(
                "XFYUN_SPEAKER_NUMBER must be an integer from 0 to 10."
            )

    def _post(
        self,
        endpoint: str,
        params: dict[str, str],
        *,
        files: dict[str, tuple[None, bytes, str]] | None = None,
        timeout: tuple[int, int] = (30, 120),
        allow_processing: bool = False,
    ) -> dict[str, Any]:
        timestamp = str(int(time.time()))
        request_params = {
            "app_id": self.app_id,
            "signa": _signature(self.app_id, self.secret_key, timestamp),
            "ts": timestamp,
            **params,
        }
        try:
            response = requests.post(
                f"{self.base_url}/{endpoint}",
                data=request_params,
                files=files,
                timeout=timeout,
            )
            response.raise_for_status()
            result = response.json()
        except requests.RequestException as exc:
            logger.warning("讯飞 LFASR %s request failed (%s).", endpoint, type(exc).__name__)
            raise LFASRError(f"讯飞 LFASR {endpoint} 请求失败，请检查网络和服务状态。") from exc
        except (ValueError, json.JSONDecodeError) as exc:
            raise LFASRError(f"讯飞 LFASR {endpoint} 返回了无效响应。") from exc

        if not isinstance(result, dict):
            raise LFASRError(f"讯飞 LFASR {endpoint} 返回了无效响应。")
        error_number = str(result.get("err_no", ""))
        if result.get("ok") != 0 and not (allow_processing and error_number == "26605"):
            message = str(result.get("failed") or "未知错误").strip()
            raise LFASRError(
                f"讯飞 LFASR {endpoint} 失败（错误码 {error_number or '未知'}）：{message}"
            )
        return result

    def _prepare(self, audio_path: Path, file_size: int) -> str:
        slice_count = math.ceil(file_size / SLICE_SIZE)
        result = self._post(
            "prepare",
            {
                "file_len": str(file_size),
                "file_name": audio_path.name,
                "slice_num": str(slice_count),
                "lfasr_type": "0",
                "has_participle": "false",
                "has_seperate": "true",
                "speaker_number": str(self.speaker_number),
                "role_type": "1",
                "track_mode": "1",
                "language": "cn",
            },
        )
        task_id = result.get("data")
        if not isinstance(task_id, str) or not task_id.strip():
            raise LFASRError("讯飞 LFASR prepare 接口没有返回任务 ID。")
        return task_id

    def _upload(self, audio_path: Path, task_id: str, file_size: int, progress: ProgressCallback | None) -> None:
        with audio_path.open("rb") as audio:
            index = 0
            uploaded = 0
            while chunk := audio.read(SLICE_SIZE):
                self._post(
                    "upload",
                    {"task_id": task_id, "slice_id": _slice_id(index)},
                    files={"content": ("content", chunk, "application/octet-stream")},
                )
                uploaded += len(chunk)
                index += 1
                if progress:
                    progress(
                        15 + int(35 * uploaded / file_size),
                        f"正在上传访谈音频至讯飞 LFASR（{uploaded}/{file_size} 字节）",
                    )

    def _wait_until_complete(
        self, task_id: str, progress: ProgressCallback | None
    ) -> None:
        deadline = time.monotonic() + MAX_TRANSCRIPTION_SECONDS
        status_messages = {
            0: "讯飞 LFASR 任务已创建，等待云端处理",
            1: "讯飞 LFASR 已接收音频，正在合并分片",
            2: "讯飞 LFASR 音频已合并，等待转写",
            3: "讯飞 LFASR 正在转写并进行说话人分离",
            4: "讯飞 LFASR 正在整理转写与说话人结果",
            5: "讯飞 LFASR 转写已完成",
            9: "讯飞 LFASR 转写结果已就绪",
        }
        while True:
            if time.monotonic() >= deadline:
                raise LFASRError("讯飞 LFASR 转写超过 5 小时仍未完成，请稍后查询服务状态。")
            result = self._post(
                "getProgress",
                {"task_id": task_id},
                allow_processing=True,
            )
            status_data = _decode_json(result.get("data"), "任务进度")
            if not isinstance(status_data, dict):
                raise LFASRError("讯飞 LFASR 返回了无法识别的任务进度。")
            try:
                status = int(status_data["status"])
            except (KeyError, TypeError, ValueError) as exc:
                raise LFASRError("讯飞 LFASR 任务进度缺少有效状态码。") from exc
            if status in {5, 9}:
                return
            if status not in {0, 1, 2, 3, 4, 5, 9}:
                raise LFASRError(f"讯飞 LFASR 返回了未知任务状态：{status}。")
            if progress:
                progress(min(90, 60 + status * 3), status_messages.get(status, "讯飞 LFASR 正在处理"))
            time.sleep(POLL_INTERVAL_SECONDS)

    def transcribe(
        self,
        audio_path: str | Path,
        progress: ProgressCallback | None = None,
    ) -> list[TranscriptSegment]:
        path = Path(audio_path)
        if not path.is_file():
            raise ValueError("Audio file does not exist.")
        file_size = path.stat().st_size
        if file_size <= 44:
            raise ValueError("Audio file is empty or invalid.")
        if file_size > MAX_AUDIO_SIZE:
            raise ValueError("Audio exceeds the LFASR 500 MB upload limit.")

        task_id = self._prepare(path, file_size)
        if progress:
            progress(15, "讯飞 LFASR 任务已创建，开始上传音频")
        self._upload(path, task_id, file_size, progress)
        self._post("merge", {"task_id": task_id, "file_name": path.name})
        if progress:
            progress(55, "音频已上传，等待讯飞 LFASR 转写和说话人分离")
        self._wait_until_complete(task_id, progress)
        result = self._post("getResult", {"task_id": task_id})
        if progress:
            progress(95, "讯飞 LFASR 转写完成，正在整理说话人和时间戳")
        return _response_segments(result.get("data"))


def transcribe_lfasr(
    audio_path: str | Path,
    progress: ProgressCallback | None = None,
) -> list[TranscriptSegment]:
    return XfyunLFASRClient().transcribe(audio_path, progress)
