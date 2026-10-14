import { describe, expect, it } from "vitest";

import { allFindingsConfirmed, buildTranscript, formatTimestamp } from "./workflow";
import type { RCMRootAnalysis, TranscriptSegment } from "./types";

const segments: TranscriptSegment[] = [
  { start: 12.4, end: 15.9, speaker_id: "Speaker 0", text: "  请提供审批记录。 " },
  { start: 60, end: 63, speaker_id: "Speaker 1", text: " " },
];

describe("transcript workflow", () => {
  it("formats precise hour, minute, and second timestamps", () => {
    expect(formatTimestamp(3661.9)).toBe("01:01:01");
  });

  it("builds evidence lines with mapped speaker names and ignores blank segments", () => {
    expect(buildTranscript(segments, { "Speaker 0": "审计师" })).toBe(
      "[00:00:12-00:00:15] 审计师: 请提供审批记录。",
    );
  });
});

describe("workpaper review", () => {
  const analysis: RCMRootAnalysis = {
    results: [
      {
        objective_no: "1",
        current_control_activities: "",
        control_frequency: "",
        walkthrough_document: "",
        control_gap: "",
        deficiency: "无",
        is_deficiency: false,
        reference: "",
      },
      {
        objective_no: "2",
        current_control_activities: "",
        control_frequency: "",
        walkthrough_document: "",
        control_gap: "",
        deficiency: "复核缺少书面证据",
        is_deficiency: true,
        reference: "00:01:15",
      },
    ],
  };

  it("requires an auditor to confirm every RCM finding before export", () => {
    expect(allFindingsConfirmed(analysis, ["1"])).toBe(false);
    expect(allFindingsConfirmed(analysis, ["1", "2"])).toBe(true);
    expect(allFindingsConfirmed(null, ["1", "2"])).toBe(false);
  });
});
