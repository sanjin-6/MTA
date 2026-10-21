import type { AudioSource, TranscriptSegment } from "./types";
import { formatClipTimestamp } from "./workflow";

export async function createTranscriptWorkbook(
  segments: TranscriptSegment[],
  audioSources: AudioSource[],
  speakerNames: Record<string, string>,
): Promise<import("exceljs").Workbook> {
  const { default: ExcelJS } = await import("exceljs");
  const workbook = new ExcelJS.Workbook();
  workbook.creator = "MTA";
  const sheet = workbook.addWorksheet("访谈逐字稿");
  sheet.columns = [
    { header: "音频文件名", key: "audioFileName", width: 32 },
    { header: "时间戳", key: "timestamp", width: 22 },
    { header: "说话人", key: "speaker", width: 24 },
    { header: "逐字稿文本", key: "transcript", width: 100 },
  ];
  sheet.views = [{ state: "frozen", ySplit: 1 }];
  sheet.getRow(1).height = 24;
  sheet.getRow(1).eachCell((cell) => {
    cell.font = { bold: true, color: { argb: "FFFFFFFF" } };
    cell.fill = { type: "pattern", pattern: "solid", fgColor: { argb: "FF1D4ED8" } };
    cell.alignment = { vertical: "middle" };
  });

  for (const segment of segments) {
    const source = audioSources.find((item) => item.source_id === segment.source_id);
    const row = sheet.addRow({
      audioFileName: source?.file.name || segment.source_name || segment.source_id || "",
      timestamp: `${formatClipTimestamp(segment.start)} - ${formatClipTimestamp(segment.end)}`,
      speaker: speakerNames[segment.speaker_id]?.trim() || segment.speaker_label || segment.speaker_id,
      transcript: segment.text,
    });
    row.getCell("timestamp").font = { bold: true, color: { argb: "FF1D4ED8" }, underline: true };
    row.getCell("timestamp").fill = {
      type: "pattern",
      pattern: "solid",
      fgColor: { argb: "FFEFF6FF" },
    };
    row.alignment = { vertical: "top", wrapText: true };
    row.getCell("transcript").alignment = { vertical: "top", wrapText: true };
  }
  sheet.autoFilter = { from: "A1", to: `D${Math.max(1, segments.length + 1)}` };

  return workbook;
}

export async function downloadTranscriptXlsx(
  segments: TranscriptSegment[],
  audioSources: AudioSource[],
  speakerNames: Record<string, string>,
): Promise<void> {
  const workbook = await createTranscriptWorkbook(segments, audioSources, speakerNames);
  const data = await workbook.xlsx.writeBuffer();
  const blob = new Blob([data], {
    type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
  });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = "访谈逐字稿.xlsx";
  document.body.append(link);
  try {
    link.click();
  } finally {
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
}
