import type {
  RCMRootAnalysis,
  TranscriptSegment,
} from "./types";

export function formatTimestamp(seconds: number): string {
  const value = Math.max(0, Math.floor(seconds));
  const hours = Math.floor(value / 3600);
  const minutes = Math.floor((value % 3600) / 60);
  const remainingSeconds = value % 60;
  return [hours, minutes, remainingSeconds]
    .map((part) => String(part).padStart(2, "0"))
    .join(":");
}

export function buildTranscript(
  segments: TranscriptSegment[],
  speakerNames: Record<string, string>,
): string {
  return segments
    .filter((segment) => segment.text.trim().length > 0)
    .map((segment) => {
      const speaker = speakerNames[segment.speaker_id]?.trim() || segment.speaker_id;
      return `[${formatTimestamp(segment.start)}-${formatTimestamp(segment.end)}] ${speaker}: ${segment.text.trim()}`;
    })
    .join("\n");
}

export function allFindingsConfirmed(
  analysis: RCMRootAnalysis | null,
  confirmedObjectiveNos: string[],
): boolean {
  return Boolean(
    analysis &&
      analysis.results.length > 0 &&
      analysis.results.every((result) => confirmedObjectiveNos.includes(result.objective_no)),
  );
}
