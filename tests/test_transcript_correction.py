from types import SimpleNamespace

import pytest

from backend import transcript_correction
from backend.llm_analyzer import LLMAnalysisError, LLMConfigurationError
from backend.schemas import TranscriptCorrectionResponse, TranscriptSegment
from backend.transcript_correction import correct_transcript


def _segment(text: str = "审批流程是怎么样") -> TranscriptSegment:
    return TranscriptSegment(
        start=1.25,
        end=2.75,
        speaker_id="Speaker 1",
        text=text,
    )


def test_qwen_corrects_text_without_changing_speaker_or_timestamps(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AUDIT_LLM_PROVIDER", "qwen")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-key")
    captured: dict[str, object] = {}
    response_body = TranscriptCorrectionResponse(
        segments=[_segment("审批流程是怎么样？")]
    ).model_dump_json()

    def create_completion(**kwargs: object) -> object:
        captured.update(kwargs)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=response_body))]
        )

    monkeypatch.setattr(
        transcript_correction,
        "OpenAI",
        lambda **kwargs: SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(create=create_completion)
            )
        ),
    )

    result = correct_transcript([_segment()])

    assert result.segments[0].text == "审批流程是怎么样？"
    assert result.segments[0].start == 1.25
    assert result.segments[0].end == 2.75
    assert result.segments[0].speaker_id == "Speaker 1"
    assert captured["response_format"] == {"type": "json_object"}
    assert "texts" in captured["messages"][0]["content"]


def test_qwen_correction_preserves_identity_when_it_returns_texts_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AUDIT_LLM_PROVIDER", "qwen")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-key")
    body = '{"texts":["审批流程是怎么样？"]}'
    monkeypatch.setattr(
        transcript_correction,
        "OpenAI",
        lambda **kwargs: SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(
                    create=lambda **kwargs: SimpleNamespace(
                        choices=[SimpleNamespace(message=SimpleNamespace(content=body))]
                    )
                )
            )
        ),
    )

    result = correct_transcript([_segment()])

    assert result.segments == [_segment("审批流程是怎么样？")]


def test_qwen_correction_accepts_legacy_segments_without_identity_fields(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AUDIT_LLM_PROVIDER", "qwen")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-key")
    body = '{"segments":[{"text":"审批流程是怎么样？"}]}'
    monkeypatch.setattr(
        transcript_correction,
        "OpenAI",
        lambda **kwargs: SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(
                    create=lambda **kwargs: SimpleNamespace(
                        choices=[SimpleNamespace(message=SimpleNamespace(content=body))]
                    )
                )
            )
        ),
    )

    result = correct_transcript([_segment()])

    assert result.segments == [_segment("审批流程是怎么样？")]


def test_qwen_correction_reports_unexpected_text_count(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AUDIT_LLM_PROVIDER", "qwen")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-key")
    body = '{"texts":[]}'
    monkeypatch.setattr(
        transcript_correction,
        "OpenAI",
        lambda **kwargs: SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(
                    create=lambda **kwargs: SimpleNamespace(
                        choices=[SimpleNamespace(message=SimpleNamespace(content=body))]
                    )
                )
            )
        ),
    )

    with pytest.raises(LLMAnalysisError, match="expected 1 corrected text"):
        correct_transcript([_segment()])


def test_openai_correction_keeps_structured_output_contract(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AUDIT_LLM_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    captured: dict[str, object] = {}
    expected = TranscriptCorrectionResponse(segments=[_segment("校对后的文本")])

    def parse_completion(**kwargs: object) -> object:
        captured.update(kwargs)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(parsed=expected))]
        )

    monkeypatch.setattr(
        transcript_correction,
        "OpenAI",
        lambda **kwargs: SimpleNamespace(
            beta=SimpleNamespace(
                chat=SimpleNamespace(
                    completions=SimpleNamespace(parse=parse_completion)
                )
            )
        ),
    )

    result = correct_transcript([_segment()])

    assert result == expected
    assert captured["response_format"] is TranscriptCorrectionResponse
    assert "Preserve start, end, and speaker_id exactly" in captured["messages"][1]["content"]


def test_qwen_correction_ignores_model_changes_to_timestamps_or_speakers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AUDIT_LLM_PROVIDER", "qwen")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-key")
    invalid_result = _segment("校对文本")
    invalid_result.speaker_id = "Speaker 0"
    body = TranscriptCorrectionResponse(segments=[invalid_result]).model_dump_json()
    monkeypatch.setattr(
        transcript_correction,
        "OpenAI",
        lambda **kwargs: SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(
                    create=lambda **kwargs: SimpleNamespace(
                        choices=[SimpleNamespace(message=SimpleNamespace(content=body))]
                    )
                )
            )
        ),
    )

    result = correct_transcript([_segment()])

    assert result.segments == [_segment("校对文本")]


def test_correction_requires_configured_provider_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AUDIT_LLM_PROVIDER", "qwen")
    monkeypatch.delenv("DASHSCOPE_API_KEY", raising=False)

    with pytest.raises(LLMConfigurationError, match="DASHSCOPE_API_KEY is not set"):
        correct_transcript([_segment()])
