import { describe, expect, it } from "vitest";

import { createTranscriptWorkbook } from "./transcriptExport";
import type { TranscriptSegment } from "./types";

describe("transcript Excel export", () => {
  it("creates a styled workbook with recording, timestamp, speaker, and transcript columns", async () => {
    const segments: TranscriptSegment[] = [{
      source_id: "recording-1",
      source_name: "访谈录音.wav",
      start: 195,
      end: 225,
      speaker_id: "Speaker 1",
      text: "每月复核付款记录。",
    }];
    const workbook = await createTranscriptWorkbook(
      segments,
      [{ source_id: "recording-1", file: new File(["audio"], "访谈录音.wav") }],
      { "Speaker 1": "财务经理" },
    );
    const sheet = workbook.getWorksheet("访谈逐字稿");

    expect(sheet).toBeDefined();
    expect([1, 2, 3, 4].map((column) => sheet?.getRow(1).getCell(column).value)).toEqual([
      "音频文件名",
      "时间戳",
      "说话人",
      "逐字稿文本",
    ]);
    expect([1, 2, 3, 4].map((column) => sheet?.getRow(2).getCell(column).value)).toEqual([
      "访谈录音.wav",
      "03:15 - 03:45",
      "财务经理",
      "每月复核付款记录。",
    ]);
    expect(sheet?.getRow(2).getCell("timestamp").font).toMatchObject({
      bold: true,
      color: { argb: "FF1D4ED8" },
      underline: true,
    });
    expect(sheet?.views[0]).toMatchObject({ state: "frozen", ySplit: 1 });
  });
});
