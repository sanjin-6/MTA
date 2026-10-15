import base64
import hashlib
import hmac
import json
import logging
import os
import shutil
import subprocess
import tempfile
from email.utils import formatdate
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import requests

from backend import voiceprint_store

logger = logging.getLogger(__name__)

VOICEPRINT_ENDPOINT = "https://api.xf-yun.com/v1/private/s1aa729d0"
VOICEPRINT_HOST = "api.xf-yun.com"
VOICEPRINT_PATH = "/v1/private/s1aa729d0"
MAX_BASE64_AUDIO_BYTES = 4 * 1024 * 1024


class VoiceprintConfigurationError(RuntimeError):
    pass


class VoiceprintError(RuntimeError):
    pass


def _decode_result(response: Any, result_key: str) -> Any:
    if not isinstance(response, dict):
        raise VoiceprintError("讯飞声纹服务返回了无效响应。")
    header = response.get("header")
    if not isinstance(header, dict):
        raise VoiceprintError("讯飞声纹服务响应缺少 header。")
    try:
        code = int(header.get("code", -1))
    except (TypeError, ValueError) as exc:
        raise VoiceprintError("讯飞声纹服务返回了无效状态码。") from exc
    if code != 0:
        message = str(header.get("message") or "未知错误")
        raise VoiceprintError(f"讯飞声纹服务失败（{code}）：{message}")

    payload = response.get("payload")
    result = payload.get(result_key) if isinstance(payload, dict) else None
    encoded = result.get("text") if isinstance(result, dict) else None
    if not isinstance(encoded, str):
        raise VoiceprintError("讯飞声纹服务响应缺少业务结果。")
    try:
        return json.loads(base64.b64decode(encoded, validate=True))
    except (ValueError, json.JSONDecodeError) as exc:
        raise VoiceprintError("讯飞声纹服务返回了无法解析的业务结果。") from exc


class XfyunVoiceprintClient:
    def __init__(self) -> None:
        self.app_id = os.getenv(
            "XFYUN_VOICEPRINT_APP_ID", os.getenv("XFYUN_APP_ID", "")
        ).strip()
        self.api_key = os.getenv("XFYUN_VOICEPRINT_API_KEY", "").strip()
        self.api_secret = os.getenv("XFYUN_VOICEPRINT_API_SECRET", "").strip()
        if not self.app_id or not self.api_key or not self.api_secret:
            raise VoiceprintConfigurationError(
                "请配置 XFYUN_APP_ID、XFYUN_VOICEPRINT_API_KEY 和 "
                "XFYUN_VOICEPRINT_API_SECRET 后再使用声纹功能。"
            )

    def _auth_url(self) -> str:
        date = formatdate(usegmt=True)
        signature_origin = (
            f"host: {VOICEPRINT_HOST}\ndate: {date}\n"
            f"POST {VOICEPRINT_PATH} HTTP/1.1"
        )
        signature = base64.b64encode(
            hmac.new(
                self.api_secret.encode("utf-8"),
                signature_origin.encode("utf-8"),
                hashlib.sha256,
            ).digest()
        ).decode("ascii")
        authorization_origin = (
            f'api_key="{self.api_key}", algorithm="hmac-sha256", '
            f'headers="host date request-line", signature="{signature}"'
        )
        authorization = base64.b64encode(
            authorization_origin.encode("utf-8")
        ).decode("ascii")
        return f"{VOICEPRINT_ENDPOINT}?{urlencode({'authorization': authorization, 'host': VOICEPRINT_HOST, 'date': date})}"

    def _request(self, params: dict[str, Any], result_key: str, audio: bytes | None = None) -> Any:
        body: dict[str, Any] = {
            "header": {"app_id": self.app_id, "status": 3},
            "parameter": {"s1aa729d0": params},
        }
        if audio is not None:
            body["payload"] = {
                "resource": {
                    "encoding": "lame",
                    "sample_rate": 16000,
                    "channels": 1,
                    "bit_depth": 16,
                    "status": 3,
                    "audio": base64.b64encode(audio).decode("ascii"),
                }
            }
        try:
            response = requests.post(
                self._auth_url(),
                data=json.dumps(body, ensure_ascii=False, separators=(",", ":")),
                headers={"Content-Type": "application/json"},
                timeout=60,
            )
            response.raise_for_status()
            return _decode_result(response.json(), result_key)
        except requests.RequestException as exc:
            logger.warning("讯飞声纹请求失败（%s）。", type(exc).__name__)
            raise VoiceprintError("讯飞声纹请求失败，请检查网络和服务配置。") from exc
        except (ValueError, json.JSONDecodeError) as exc:
            raise VoiceprintError("讯飞声纹服务返回了无效 JSON。") from exc

    def create_group(self, group_id: str) -> None:
        params = {
            "func": "createGroup",
            "groupId": group_id,
            "createGroupRes": {"encoding": "utf8", "compress": "raw", "format": "json"},
        }
        self._request(params, "createGroupRes")

    def query_features(self, group_id: str) -> Any:
        params = {
            "func": "queryFeatureList",
            "groupId": group_id,
            "queryFeatureListRes": {
                "encoding": "utf8",
                "compress": "raw",
                "format": "json",
            },
        }
        return self._request(params, "queryFeatureListRes")

    def register(self, group_id: str, feature_id: str, name: str, audio_path: Path) -> None:
        audio = _audio_as_mp3(audio_path)
        params = {
            "func": "createFeature",
            "groupId": group_id,
            "featureId": feature_id,
            "featureInfo": name,
            "createFeatureRes": {"encoding": "utf8", "compress": "raw", "format": "json"},
        }
        self._request(params, "createFeatureRes", audio)

    def delete(self, group_id: str, feature_id: str) -> None:
        params = {
            "func": "deleteFeature",
            "groupId": group_id,
            "featureId": feature_id,
            "deleteFeatureRes": {"encoding": "utf8", "compress": "raw", "format": "json"},
        }
        self._request(params, "deleteFeatureRes")

    def search(self, group_id: str, audio_path: Path) -> list[dict[str, Any]]:
        audio = _audio_as_mp3(audio_path)
        params = {
            "func": "searchFea",
            "groupId": group_id,
            "topK": 1,
            "searchFeaRes": {"encoding": "utf8", "compress": "raw", "format": "json"},
        }
        result = self._request(params, "searchFeaRes", audio)
        if isinstance(result, dict):
            scores = result.get("scoreList")
        else:
            scores = result
        if not isinstance(scores, list):
            raise VoiceprintError("讯飞声纹 1:N 响应中缺少 scoreList。")
        matches: list[dict[str, Any]] = []
        for item in scores:
            if not isinstance(item, dict):
                continue
            feature_id = item.get("featureId")
            score = item.get("score")
            if not isinstance(feature_id, str):
                continue
            try:
                numeric_score = float(score)
            except (TypeError, ValueError):
                continue
            if not 0 <= numeric_score <= 1:
                raise VoiceprintError("讯飞声纹服务返回了范围无效的相似度。")
            name = voiceprint_store.profile_name(feature_id)
            if name:
                matches.append(
                    {
                        "feature_id": feature_id,
                        "display_name": name,
                        "score": numeric_score,
                    }
                )
        return matches


def _audio_as_mp3(audio_path: Path) -> bytes:
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        raise VoiceprintError("未找到 FFmpeg，无法准备讯飞声纹音频。")
    handle = tempfile.NamedTemporaryFile(prefix="mta-voiceprint-", suffix=".mp3", delete=False)
    output_path = Path(handle.name)
    handle.close()
    try:
        try:
            result = subprocess.run(
                [
                    ffmpeg,
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-y",
                    "-i",
                    str(audio_path),
                    "-vn",
                    "-ac",
                    "1",
                    "-ar",
                    "16000",
                    "-codec:a",
                    "libmp3lame",
                    "-b:a",
                    "32k",
                    str(output_path),
                ],
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise VoiceprintError("FFmpeg 转换声纹样本超时。") from exc
        if result.returncode != 0 or not output_path.is_file():
            raise VoiceprintError("FFmpeg 无法转换声纹样本音频。")
        audio = output_path.read_bytes()
        if not audio:
            raise VoiceprintError("声纹样本音频为空。")
        if len(base64.b64encode(audio)) > MAX_BASE64_AUDIO_BYTES:
            raise ValueError("声纹样本超过讯飞 4 MB 的 Base64 音频限制，请上传较短样本。")
        return audio
    finally:
        output_path.unlink(missing_ok=True)
