import { useEffect, useState } from "react";
import { Fingerprint, LoaderCircle, Trash2, UserRoundPlus } from "lucide-react";

import { deleteVoiceprint, listVoiceprints, registerVoiceprint } from "../api";
import type { VoiceprintProfile } from "../types";

export default function VoiceprintManager() {
  const [profiles, setProfiles] = useState<VoiceprintProfile[]>([]);
  const [displayName, setDisplayName] = useState("");
  const [sample, setSample] = useState<File | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const refreshProfiles = async (): Promise<boolean> => {
    setError("");
    try {
      setProfiles(await listVoiceprints());
      return true;
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "读取声纹档案失败。");
      return false;
    }
  };

  useEffect(() => {
    void refreshProfiles();
  }, []);

  const register = async () => {
    if (!sample || !displayName.trim()) return;
    setLoading(true);
    setError("");
    setNotice("");
    try {
      await registerVoiceprint(displayName.trim(), sample);
      setDisplayName("");
      setSample(null);
      if (await refreshProfiles()) setNotice("声纹样本已登记。");
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "登记声纹失败。");
    } finally {
      setLoading(false);
    }
  };

  const remove = async (profile: VoiceprintProfile) => {
    if (!window.confirm(`确定删除 ${profile.display_name} 的云端声纹档案吗？`)) return;
    setLoading(true);
    setError("");
    setNotice("");
    try {
      await deleteVoiceprint(profile.feature_id);
      if (await refreshProfiles()) setNotice(`已删除 ${profile.display_name} 的声纹档案。`);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "删除声纹档案失败。");
    } finally {
      setLoading(false);
    }
  };

  return (
    <section className="rounded-2xl border border-violet-200 bg-white p-5 shadow-sm sm:p-7">
      <div className="flex items-center gap-2">
        <Fingerprint size={18} className="text-violet-700" />
        <h2 className="font-bold text-slate-900">登记声纹身份</h2>
        <span className="ml-auto text-xs text-slate-500">{profiles.length} 个档案</span>
      </div>
      <p className="mt-2 text-xs leading-5 text-slate-600">
        上传本人授权的清晰语音样本，登记后 MTA 会为每位访谈说话人查询一个讯飞声纹候选。候选姓名和相似度仅供参考，需由审计人员确认；未确认前逐字稿保留讯飞匿名编号。
      </p>
      <div className="mt-4 grid gap-3 sm:grid-cols-[1fr_1fr_auto]">
        <label className="text-xs font-medium text-slate-600">
          登记姓名
          <input
            value={displayName}
            maxLength={100}
            onChange={(event) => setDisplayName(event.target.value)}
            placeholder="例如：李经理"
            className="mt-1.5 w-full rounded-lg border border-slate-300 px-3 py-2.5 text-sm text-slate-800 outline-none focus:border-violet-400 focus:ring-2 focus:ring-violet-100"
          />
        </label>
        <label className="text-xs font-medium text-slate-600">
          授权语音样本
          <input
            type="file"
            accept=".mp3,.wav,.m4a,audio/mpeg,audio/wav,audio/mp4"
            onChange={(event) => setSample(event.currentTarget.files?.[0] ?? null)}
            className="mt-1.5 block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs text-slate-600 file:mr-3 file:rounded-md file:border-0 file:bg-violet-50 file:px-2.5 file:py-1.5 file:text-xs file:font-semibold file:text-violet-700"
          />
        </label>
        <button
          type="button"
          onClick={() => void register()}
          disabled={!displayName.trim() || !sample || loading}
          className="inline-flex items-center justify-center gap-2 self-end rounded-lg bg-violet-700 px-4 py-2.5 text-sm font-semibold text-white hover:bg-violet-600 disabled:cursor-not-allowed disabled:opacity-50"
        >
          {loading ? <LoaderCircle size={15} className="animate-spin" /> : <UserRoundPlus size={15} />}
          登记
        </button>
      </div>
      {sample && (
        <p className="mt-2 text-xs text-slate-500">{sample.name} · {(sample.size / 1024 / 1024).toFixed(1)} MB</p>
      )}
      {profiles.length > 0 && (
        <ul className="mt-4 divide-y divide-slate-100 rounded-xl border border-slate-200">
          {profiles.map((profile) => (
            <li key={profile.feature_id} className="flex items-center justify-between gap-3 px-3.5 py-2.5">
              <span className="flex min-w-0 items-center gap-2 text-sm font-medium text-slate-800">
                <Fingerprint size={15} className="shrink-0 text-violet-600" />{profile.display_name}
              </span>
              <button
                type="button"
                onClick={() => void remove(profile)}
                disabled={loading}
                aria-label={`删除${profile.display_name}声纹档案`}
                className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs font-semibold text-rose-700 hover:bg-rose-50 disabled:opacity-50"
              >
                <Trash2 size={13} />删除
              </button>
            </li>
          ))}
        </ul>
      )}
      {error && <p role="alert" className="mt-3 rounded-lg bg-rose-50 px-3 py-2 text-xs text-rose-800">{error}</p>}
      {notice && <p role="status" className="mt-3 rounded-lg bg-emerald-50 px-3 py-2 text-xs text-emerald-800">{notice}</p>}
    </section>
  );
}
