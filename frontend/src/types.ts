export interface RCMObjective {
  objective_no: string;
  control_objective: string;
  key_procedure: string;
  worksheet_row: number;
}

export interface TranscriptSegment {
  start: number;
  end: number;
  speaker_id: string;
  text: string;
}

export interface TranscriptResponse {
  segments: TranscriptSegment[];
}

export interface RCMRowAnalysis {
  objective_no: string;
  current_control_activities: string;
  control_frequency: string;
  walkthrough_document: string;
  control_gap: string;
  deficiency: string;
  is_deficiency: boolean;
  reference: string;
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
  error?: string | null;
}
