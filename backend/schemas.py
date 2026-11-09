from typing import Literal

from pydantic import BaseModel, Field, model_validator


class TranscriptSegment(BaseModel):
    start: float = Field(ge=0)
    end: float = Field(ge=0)
    speaker_id: str = Field(min_length=1)
    text: str = Field(min_length=1)

    @model_validator(mode="after")
    def end_follows_start(self) -> "TranscriptSegment":
        if self.end < self.start:
            raise ValueError("Transcript segment end must not precede its start.")
        return self


class SpeakerMatch(BaseModel):
    speaker_id: str = Field(min_length=1)
    candidate_name: str = Field(min_length=1)
    score: float = Field(ge=0, le=1)


class RCMObjective(BaseModel):
    objective_no: str
    control_objective: str
    key_procedure: str = ""
    worksheet_row: int = Field(ge=1)
    category: str = Field(
        default="",
        description="Key Procedure group the objective belongs to; used only for grouping analysis requests",
    )


class ActivityPoint(BaseModel):
    activity_id: str = Field(min_length=1)
    text: str = Field(min_length=1)
    evidence_ids: list[str] = Field(default_factory=list)


class EvidenceReference(BaseModel):
    evidence_id: str = ""
    source_id: str = Field(min_length=1)
    source_name: str = ""
    start: float = Field(ge=0)
    end: float = Field(gt=0)
    speaker: str = ""
    quote: str = ""
    shared_objectives: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def end_follows_start(self) -> "EvidenceReference":
        if self.end <= self.start:
            raise ValueError("Evidence end must be greater than its start.")
        return self


class InterviewFact(BaseModel):
    summary: str = Field(min_length=1)
    evidence: list[EvidenceReference] = Field(min_length=1)
    risk: bool = Field(
        default=False,
        description="Whether this fact indicates an unexecuted, absent, or risky control.",
    )


class InterviewSemanticSummary(BaseModel):
    facts: list[InterviewFact] = Field(default_factory=list)


class RCMDiagnosisItem(BaseModel):
    rcm_id: str = Field(description="Exact RCM control objective identifier")
    control_objective: str = Field(description="Exact control objective from the RCM")
    conclusion_status: Literal["effective", "deficient"] | None = Field(
        default=None,
        description="Diagnosis status; null means no conclusion was reached",
    )
    is_ai_inferred: bool = Field(
        default=False,
        description="Whether the conclusion includes AI logical inference",
    )
    is_insufficient_evidence: bool = Field(
        default=False,
        description="Whether related interview evidence is insufficient to conclude",
    )
    source_quote_snippets: list[str] = Field(
        default_factory=list,
        description="Verbatim quote snippets from the original transcript",
    )
    defects_identified: str | None = Field(
        default=None,
        description="Description of the identified control deficiency",
    )


class RCMRowAnalysis(RCMDiagnosisItem):
    objective_no: str = Field(description="Exact objective identifier from the RCM")
    rcm_id: str = Field(default="", description="Control point number from the RCM")
    control_objective: str = ""
    historical_status: str = Field(default="", description="Status recorded in the historical workpaper")
    updated_status: str = Field(default="", description="Status after incremental update or review")
    change_type: str = Field(default="", description="无变动 / 状态修正 / 新增缺陷")
    current_control_activities: str = Field(description="Control activities actually described in the interview")
    control_frequency: str = Field(description="Frequency of the control activities, or '未提及'")
    walkthrough_document: str = Field(description="Walkthrough summary grounded in interview evidence")
    control_gap: str = Field(description="Difference between the control objective and described practice")
    deficiency: str = Field(description="Deficiency description, or '无' if none is evidenced")
    is_deficiency: bool
    reference: str = Field(description="Transcript timestamps supporting the conclusion, or '无'")
    evidence: list[EvidenceReference] = Field(default_factory=list)
    activity_points: list[ActivityPoint] = Field(
        default_factory=list,
        description="Explicit mapping from each control activity to evidence IDs",
    )
    validation_warning: str = Field(
        default="",
        description="Server-generated evidence validation warning; leave empty in model output",
    )
    evidence_review_warning: str = Field(
        default="",
        description="Server-generated warning for evidence shared across RCM objectives",
    )
    manual_review_override: bool = Field(
        default=False,
        description="Explicit human approval to export a finding despite its evidence warning",
    )
    manual_review_note: str = Field(
        default="",
        description="Reviewer rationale for overriding the evidence warning",
    )

    @model_validator(mode="before")
    @classmethod
    def normalize_conclusion_status(cls, value: object) -> object:
        if not isinstance(value, dict) or "conclusion_status" not in value:
            return value

        normalized = dict(value)
        raw_status = normalized["conclusion_status"]
        if isinstance(raw_status, str):
            status_text = raw_status.strip().casefold()
        else:
            status_text = ""

        status_mapping = {
            "effective": "effective",
            "deficient": "deficient",
            "0": "deficient",
            "1": "effective",
            "2": None,
        }
        if type(raw_status) is int:
            status_text = str(raw_status)
        elif isinstance(raw_status, float) and raw_status.is_integer():
            status_text = str(int(raw_status))
        elif raw_status is None:
            normalized["conclusion_status"] = None
            return normalized
        elif not isinstance(raw_status, str):
            status_text = ""

        if status_text in status_mapping:
            mapped_status = status_mapping[status_text]
            normalized["conclusion_status"] = mapped_status
            if mapped_status == "deficient":
                normalized["is_deficiency"] = True
            elif mapped_status == "effective":
                normalized.update(
                    {
                        "is_deficiency": False,
                        "defects_identified": None,
                        "deficiency": "",
                    }
                )
            if mapped_status is not None:
                return normalized
        normalized["conclusion_status"] = None

        evidence = normalized.get("evidence")
        snippets = normalized.get("source_quote_snippets")
        quote_snippets = (
            [snippet for snippet in snippets if isinstance(snippet, str) and snippet.strip()]
            if isinstance(snippets, list)
            else []
        )
        evidence_quotes = (
            [
                item.get("quote", "").strip()
                for item in evidence
                if isinstance(item, dict)
                and isinstance(item.get("quote"), str)
                and item["quote"].strip()
            ]
            if isinstance(evidence, list)
            else []
        )
        quote_snippets = quote_snippets or evidence_quotes
        if not quote_snippets:
            return cls._clear_unmentioned_diagnosis(normalized)

        normalized.update(
            {
                "conclusion_status": None,
                "is_ai_inferred": False,
                "is_insufficient_evidence": True,
                "source_quote_snippets": quote_snippets,
                "defects_identified": None,
                "control_gap": "",
                "deficiency": "",
                "is_deficiency": False,
                "updated_status": "",
                "change_type": "",
            }
        )
        return normalized

    @staticmethod
    def _clear_unmentioned_diagnosis(value: dict[str, object]) -> dict[str, object]:
        value.update(
            {
                "conclusion_status": None,
                "is_ai_inferred": False,
                "is_insufficient_evidence": False,
                "source_quote_snippets": [],
                "defects_identified": None,
                "current_control_activities": "",
                "control_frequency": "",
                "walkthrough_document": "",
                "control_gap": "",
                "deficiency": "",
                "is_deficiency": False,
                "updated_status": "",
                "change_type": "",
                "reference": "",
                "evidence": [],
            }
        )
        return value

    @model_validator(mode="after")
    def fill_rcm_id(self) -> "RCMRowAnalysis":
        if not self.rcm_id:
            self.rcm_id = self.objective_no
        return self


class RCMRootAnalysis(BaseModel):
    results: list[RCMRowAnalysis]


class RCMPreview(BaseModel):
    objectives: list[RCMObjective]


class TranscriptResponse(BaseModel):
    segments: list[TranscriptSegment]
    speaker_matches: list[SpeakerMatch] = Field(default_factory=list)


class TranscriptCorrectionRequest(BaseModel):
    segments: list[TranscriptSegment] = Field(min_length=1)


class TranscriptCorrectionResponse(BaseModel):
    segments: list[TranscriptSegment]


class TranscriptionJobResponse(BaseModel):
    job_id: str
    status: Literal["queued", "running", "completed", "failed"]
    progress: int = Field(ge=0, le=100)
    message: str
    segments: list[TranscriptSegment] | None = None
    speaker_matches: list[SpeakerMatch] = Field(default_factory=list)
    error: str | None = None


class RCMAnalysisJobResponse(BaseModel):
    job_id: str
    status: Literal["queued", "running", "completed", "failed"]
    progress: int = Field(ge=0, le=100)
    stage: str
    message: str
    analysis: RCMRootAnalysis | None = None
    batch_results: list[RCMRowAnalysis] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    error: str | None = None


class VoiceprintProfile(BaseModel):
    feature_id: str = Field(min_length=1)
    display_name: str = Field(min_length=1)
