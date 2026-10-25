import type { RCMObjective, RCMRowAnalysis, TranscriptSegment } from "./types";

export type RcmStatusFilter = "all" | "diagnosed" | "compliant" | "risk" | "unassessed" | "pending";

export function hasRcmClassification(result: RCMRowAnalysis): boolean {
  return Boolean(
    result.current_control_activities ||
    result.control_frequency ||
    result.walkthrough_document ||
    result.control_gap ||
    result.deficiency ||
    result.reference ||
    result.updated_status ||
    result.change_type ||
    result.conclusion_status != null ||
    result.is_insufficient_evidence ||
    (result.source_quote_snippets?.length ?? 0) > 0 ||
    result.is_deficiency,
  );
}

export function getRcmExportValidationIssues(results: RCMRowAnalysis[]): RCMRowAnalysis[] {
  return results.filter((result) => Boolean(result.validation_warning && hasRcmClassification(result) && !result.manual_review_override));
}

export function isRcmDefectAssessmentPending(result: RCMRowAnalysis): boolean {
  if (result.conclusion_status === "effective" || result.conclusion_status === "deficient") {
    return false;
  }
  if (result.is_insufficient_evidence) return true;
  return Boolean(
    hasRcmClassification(result) &&
    !result.is_deficiency &&
    !(result.control_frequency ?? "").trim() &&
    !(result.updated_status ?? "").trim(),
  );
}

export function summarizeRcm(
  objectives: RCMObjective[],
  results: RCMRowAnalysis[],
) {
  const byId = new Map(results.map((result) => [result.objective_no, result]));
  let diagnosed = 0;
  let compliant = 0;
  let risks = 0;
  for (const objective of objectives) {
    const result = byId.get(objective.objective_no);
    if (!result || !hasRcmClassification(result)) continue;
    diagnosed += 1;
    if (result.conclusion_status === "deficient" || result.is_deficiency) risks += 1;
    else if (
      result.conclusion_status === "effective" ||
      !isRcmDefectAssessmentPending(result)
    ) compliant += 1;
  }
  return {
    total: objectives.length,
    diagnosed,
    compliant,
    risks,
    pending: objectives.length - diagnosed,
  };
}

export function filterRcmObjectives(
  objectives: RCMObjective[],
  results: RCMRowAnalysis[],
  query: string,
  status: RcmStatusFilter,
): RCMObjective[] {
  const byId = new Map(results.map((result) => [result.objective_no, result]));
  const normalizedQuery = query.trim().toLocaleLowerCase();
  return objectives.filter((objective) => {
    const result = byId.get(objective.objective_no);
    const matchesQuery = !normalizedQuery || [
      objective.objective_no,
      objective.control_objective,
      objective.key_procedure,
      result?.current_control_activities ?? "",
      result?.control_gap ?? "",
      result?.deficiency ?? "",
      result?.change_type ?? "",
      result?.validation_warning ?? "",
      ...(result?.evidence ?? []).flatMap((evidence) => [
        evidence.source_name ?? "",
        evidence.speaker ?? "",
        evidence.quote ?? "",
      ]),
    ].some((value) => value.toLocaleLowerCase().includes(normalizedQuery));
    if (!matchesQuery) return false;
    const classified = result ? hasRcmClassification(result) : false;
    switch (status) {
      case "diagnosed":
        return Boolean(result && classified);
      case "compliant":
        return Boolean(result && classified && (
          result.conclusion_status === "effective" ||
          (result.conclusion_status == null && !result.is_deficiency && !isRcmDefectAssessmentPending(result))
        ));
      case "risk":
        return Boolean(result && classified && (
          result.conclusion_status === "deficient" || result.is_deficiency
        ));
      case "unassessed":
        return Boolean(result && classified && isRcmDefectAssessmentPending(result));
      case "pending":
        return !result || !classified;
      default:
        return true;
    }
  });
}

export function formatTimestamp(seconds: number): string {
  const value = Math.max(0, Math.floor(seconds));
  const hours = Math.floor(value / 3600);
  const minutes = Math.floor((value % 3600) / 60);
  const remainingSeconds = value % 60;
  return [hours, minutes, remainingSeconds]
    .map((part) => String(part).padStart(2, "0"))
    .join(":");
}

export function filterTranscriptSegments(
  segments: TranscriptSegment[],
  sourceId: string | null,
): Array<{ segment: TranscriptSegment; index: number }> {
  return segments
    .map((segment, index) => ({ segment, index }))
    .filter(({ segment }) => !sourceId || segment.source_id === sourceId);
}

export function formatClipTimestamp(seconds: number): string {
  const timestamp = formatTimestamp(seconds);
  return timestamp.startsWith("00:") ? timestamp.slice(3) : timestamp;
}

export function clampPlaybackTime(seconds: number, start: number, end: number): number {
  return Math.min(end, Math.max(start, seconds));
}

export function buildTranscript(
  segments: TranscriptSegment[],
  speakerNames: Record<string, string>,
  includeSourceMetadata = false,
): string {
  return segments
    .filter((segment) => segment.text.trim().length > 0)
    .map((segment) => {
      const speaker =
        speakerNames[segment.speaker_id]?.trim() ||
        segment.speaker_label ||
        segment.speaker_id;
      const sourceName = (segment.source_name ?? "unknown").replace(/[\r\n\];]/g, "_");
      const source = includeSourceMetadata && segment.source_id
        ? `[source_id=${segment.source_id}; file=${sourceName}] `
        : "";
      return `${source}[${formatTimestamp(segment.start)}-${formatTimestamp(segment.end)}] ${speaker}: ${segment.text.trim()}`;
    })
    .join("\n");
}

export function evidenceContext(
  segments: TranscriptSegment[],
  sourceId: string,
  start: number,
  end: number,
): { start: number; end: number; dialogue: TranscriptSegment[] } | null {
  const sourceSegments = segments
    .map((segment, index) => ({ segment, index }))
    .filter(({ segment }) => segment.source_id === sourceId)
    .sort((left, right) => left.segment.start - right.segment.start);
  if (!sourceSegments.length) return null;

  const turns: Array<{ start: number; end: number; segments: TranscriptSegment[] }> = [];
  for (const { segment } of sourceSegments) {
    const currentTurn = turns.at(-1);
    if (currentTurn?.segments[0].speaker_id === segment.speaker_id) {
      currentTurn.end = segment.end;
      currentTurn.segments.push(segment);
    } else {
      turns.push({ start: segment.start, end: segment.end, segments: [segment] });
    }
  }

  const firstEvidenceTurn = turns.findIndex(
    (turn) => turn.end >= start && turn.start <= end,
  );
  if (firstEvidenceTurn < 0) return null;
  const lastEvidenceTurn = turns.reduce(
    (last, turn, index) => turn.end >= start && turn.start <= end ? index : last,
    firstEvidenceTurn,
  );
  const firstContextTurn = Math.max(0, firstEvidenceTurn - 2);
  const lastContextTurn = Math.min(turns.length - 1, lastEvidenceTurn + 2);
  const dialogue = turns
    .slice(firstContextTurn, lastContextTurn + 1)
    .flatMap((turn) => turn.segments);

  return {
    start: turns[firstContextTurn].start,
    end: turns[lastContextTurn].end,
    dialogue,
  };
}
