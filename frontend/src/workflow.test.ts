import { describe, expect, it } from "vitest";

import {
  buildTranscript,
  clampPlaybackTime,
  evidenceContext,
  formatTimestamp,
} from "./workflow";
import type { TranscriptSegment } from "./types";

const segments: TranscriptSegment[] = [
  { start: 12.4, end: 15.9, speaker_id: "Speaker 0", text: "  请提供审批记录。 " },
  { start: 60, end: 63, speaker_id: "Speaker 1", text: " " },
];

describe("transcript workflow", () => {
  it("formats precise hour, minute, and second timestamps", () => {
    expect(formatTimestamp(3661.9)).toBe("01:01:01");
  });

  it("keeps evidence playback within the dialogue context interval", () => {
    expect(clampPlaybackTime(35, 41, 88)).toBe(41);
    expect(clampPlaybackTime(63, 41, 88)).toBe(63);
    expect(clampPlaybackTime(95, 41, 88)).toBe(88);
  });

  it("builds evidence lines with mapped speaker names and ignores blank segments", () => {
    expect(buildTranscript(segments, { "Speaker 0": "审计师" })).toBe(
      "[00:00:12-00:00:15] 审计师: 请提供审批记录。",
    );
  });

  it("adds recording identifiers for evidence-grounded analysis prompts", () => {
    expect(buildTranscript([
      { ...segments[0], source_id: "recording-1", source_name: "interview.wav" },
    ], {}, true)).toContain("[source_id=recording-1; file=interview.wav]");
  });

  it("expands an evidence citation to include the surrounding dialogue turns", () => {
    const conversation: TranscriptSegment[] = [
      { start: 0, end: 1, speaker_id: "A", source_id: "r1", text: "前一问" },
      { start: 1, end: 2, speaker_id: "B", source_id: "r1", text: "前一答" },
      { start: 2, end: 3, speaker_id: "A", source_id: "r1", text: "引用问题" },
      { start: 3, end: 4, speaker_id: "B", source_id: "r1", text: "引用回答" },
      { start: 4, end: 5, speaker_id: "A", source_id: "r1", text: "后一问" },
      { start: 5, end: 6, speaker_id: "B", source_id: "r1", text: "后一答" },
    ];

    expect(evidenceContext(conversation, "r1", 2, 4)?.dialogue.map((item) => item.text)).toEqual(
      ["前一问", "前一答", "引用问题", "引用回答", "后一问", "后一答"],
    );
    expect(evidenceContext(conversation, "r1", 9, 10)).toBeNull();
  });
});
