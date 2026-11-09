export interface RCMObjective {
  objective_no: string;
  control_objective: string;
  key_procedure: string;
  worksheet_row: number;
  category?: string;
}

export interface TranscriptSegment {
  start: number;
  end: number;
  speaker_id: string;
  text: string;
  source_id?: string;
  source_name?: string;
  speaker_label?: string;
}

export type SpeakerRole = "interviewer" | "interviewee";

export interface AudioSource {
  source_id: string;
  file: File;
}

export interface AudioSourceUrl extends AudioSource {
  url: string;
}

export interface TranscriptResponse {
  segments: TranscriptSegment[];
  speaker_matches?: SpeakerMatch[];
}

export interface SpeakerMatch {
  speaker_id: string;
  candidate_name: string;
  score: number;
}

export interface VoiceprintProfile {
  feature_id: string;
  display_name: string;
}

export interface RCMRowAnalysis {
  objective_no: string;
  rcm_id?: string;
  control_objective?: string;
  conclusion_status?: "effective" | "deficient" | null;
  is_ai_inferred?: boolean;
  is_insufficient_evidence?: boolean;
  source_quote_snippets?: string[];
  defects_identified?: string | null;
  historical_status?: string;
  updated_status?: string;
  change_type?: string;
  current_control_activities: string;
  control_frequency: string;
  walkthrough_document: string;
  control_gap: string;
  deficiency: string;
  is_deficiency: boolean;
  reference: string;
  evidence: EvidenceReference[];
  activity_points?: ActivityPoint[];
  validation_warning?: string;
  evidence_review_warning?: string;
  manual_review_override?: boolean;
  manual_review_note?: string;
}

export interface ActivityPoint {
  activity_id: string;
  text: string;
  evidence_ids: string[];
}

export interface EvidenceReference {
  evidence_id?: string;
  source_id: string;
  source_name?: string;
  start: number;
  end: number;
  speaker?: string;
  quote?: string;
  shared_objectives?: string[];
}

export interface RCMRootAnalysis {
  results: RCMRowAnalysis[];
}

export type JobStatus = "queued" | "running" | "completed" | "failed";

export interface TranscriptionJob {
  job_id: string;
  status: JobStatus;
  progress: number;
  message: string;
  segments?: TranscriptSegment[] | null;
  speaker_matches?: SpeakerMatch[];
  error?: string | null;
}

export interface RCMAnalysisJob {
  job_id: string;
  status: JobStatus;
  progress: number;
  stage: string;
  message: string;
  analysis?: RCMRootAnalysis | null;
  batch_results?: RCMRowAnalysis[];
  warnings?: string[];
  error?: string | null;
}
