import { CheckCircle2, ShieldCheck, Undo2 } from "lucide-react";
import { useState } from "react";

import type { RCMRowAnalysis } from "../types";
import { isRcmEvidenceOverrideConfirmed } from "../workflow";

const DEFAULT_NOTE = "已人工回听录音并确认证据充分。";

export default function EvidenceOverrideControl({
  result,
  onUpdate,
}: {
  result: RCMRowAnalysis;
  onUpdate: (objectiveNo: string, update: Partial<RCMRowAnalysis>) => void;
}) {
  const [drafting, setDrafting] = useState(false);
  const [note, setNote] = useState(DEFAULT_NOTE);
  const confirmed = isRcmEvidenceOverrideConfirmed(result);

  if (confirmed) {
    return (
      <span className="inline-flex flex-wrap items-center gap-2">
        <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-2 py-0.5 text-[11px] font-bold text-emerald-800">
          <CheckCircle2 size={12} />已人工确认证据充足
        </span>
        <span className="break-all text-[11px] text-slate-500">复核说明：{result.manual_review_note}</span>
        <button
          type="button"
          onClick={() => onUpdate(result.objective_no, { manual_review_override: false, manual_review_note: "" })}
          className="inline-flex items-center gap-1 rounded-md border border-slate-300 bg-white px-2 py-0.5 text-[11px] font-semibold text-slate-600 hover:bg-slate-50"
          aria-label={`撤销控制目标 ${result.objective_no} 的人工确认`}
        >
          <Undo2 size={12} />撤销
        </button>
      </span>
    );
  }

  if (!drafting) {
    return (
      <button
        type="button"
        onClick={() => setDrafting(true)}
        className="inline-flex items-center gap-1 rounded-md border border-emerald-300 bg-emerald-50 px-2 py-0.5 text-[11px] font-bold text-emerald-800 hover:bg-emerald-100"
        aria-label={`将控制目标 ${result.objective_no} 标记为证据充足`}
      >
        <ShieldCheck size={12} />标记证据充足
      </button>
    );
  }

  return (
    <span className="block w-full rounded-lg border border-emerald-300 bg-white p-2">
      <label className="block text-[11px] font-semibold text-slate-700">
        复核说明（必填，会写入导出工作簿的隐藏复核记录页）
        <textarea
          value={note}
          onChange={(event) => setNote(event.target.value)}
          rows={2}
          className="mt-1 block w-full rounded-md border border-slate-300 px-2 py-1 text-xs font-normal text-slate-700 outline-none focus:border-emerald-400 focus:ring-2 focus:ring-emerald-100"
        />
      </label>
      <span className="mt-2 flex flex-wrap items-center gap-2">
        <button
          type="button"
          disabled={!note.trim()}
          onClick={() => {
            onUpdate(result.objective_no, {
              manual_review_override: true,
              manual_review_note: note.trim(),
            });
            setDrafting(false);
          }}
          className="rounded-md bg-emerald-600 px-2.5 py-1 text-[11px] font-bold text-white hover:bg-emerald-700 disabled:cursor-not-allowed disabled:opacity-50"
        >
          确认放行
        </button>
        <button
          type="button"
          onClick={() => setDrafting(false)}
          className="rounded-md border border-slate-300 px-2.5 py-1 text-[11px] font-semibold text-slate-600 hover:bg-slate-50"
        >
          取消
        </button>
        <span className="text-[11px] text-slate-400">仅在你已人工核对录音或逐字稿后使用</span>
      </span>
    </span>
  );
}
