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


class EvidenceReference(BaseModel):
    source_id: str = Field(min_length=1)
    source_name: str = ""
    start: float = Field(ge=0)
    end: float = Field(gt=0)

    @model_validator(mode="after")
    def end_follows_start(self) -> "EvidenceReference":
        if self.end <= self.start:
            raise ValueError("Evidence end must be greater than its start.")
        return self


class RCMRowAnalysis(BaseModel):
    objective_no: str = Field(description="Exact objective identifier from the RCM")
    current_control_activities: str = Field(description="Control activities actually described in the interview")
    control_frequency: str = Field(description="Frequency of the control activities, or '未提及'")
    walkthrough_document: str = Field(description="Walkthrough summary grounded in interview evidence")
    control_gap: str = Field(description="Difference between the control objective and described practice")
    deficiency: str = Field(description="Deficiency description, or '无' if none is evidenced")
    is_deficiency: bool
    reference: str = Field(description="Transcript timestamps supporting the conclusion, or '无'")
    evidence: list[EvidenceReference] = Field(default_factory=list)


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
    error: str | None = None


class VoiceprintProfile(BaseModel):
    feature_id: str = Field(min_length=1)
    display_name: str = Field(min_length=1)
