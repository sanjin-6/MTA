import json
import os
from datetime import timedelta

import pandas as pd
import requests
import streamlit as st

from backend.workflow import analysis_fingerprint

API_URL = os.getenv("AUDIT_API_URL", "http://127.0.0.1:8000").rstrip("/")

st.set_page_config(page_title="内控审计访谈助手", page_icon="🎙️", layout="wide")
st.title("内控审计访谈智能化工具")
st.caption("上传访谈录音与 RCM，校对逐字稿，生成结构化走访记录和 Excel 审计底稿。")


def _upload_identity(uploaded_file):
    if uploaded_file is None:
        return None
    return (
        getattr(uploaded_file, "file_id", None),
        uploaded_file.name,
        uploaded_file.size,
    )


rcm_identity = _upload_identity(st.session_state.get("rcm_upload"))
audio_identity = _upload_identity(st.session_state.get("audio_upload"))
if st.session_state.get("active_rcm_identity") != rcm_identity:
    st.session_state.active_rcm_identity = rcm_identity
    st.session_state.rcm_objectives = []
    st.session_state.analysis_results = None
    st.session_state.analysis_fingerprint = None
    st.session_state.export_fingerprint = None
    st.session_state.export_data = None
if st.session_state.get("active_audio_identity") != audio_identity:
    st.session_state.active_audio_identity = audio_identity
    st.session_state.transcript_segments = None
    st.session_state.edited_transcript_rows = None
    st.session_state.analysis_results = None
    st.session_state.analysis_fingerprint = None
    st.session_state.export_fingerprint = None
    st.session_state.export_data = None


def _api_error(response: requests.Response) -> str:
    try:
        detail = response.json().get("detail", response.text)
    except ValueError:
        detail = response.text
    return str(detail)


def _timestamp(seconds: float) -> str:
    return str(timedelta(seconds=int(seconds)))


with st.sidebar:
    st.header("项目文件")
    audio_file = st.file_uploader(
        "访谈录音（最大 500 MB）",
        type=["mp3", "wav", "m4a"],
        key="audio_upload",
    )
    rcm_file = st.file_uploader("RCM 工作簿（.xlsx）", type=["xlsx"], key="rcm_upload")
    st.caption(f"后端服务：`{API_URL}`")

    if rcm_file is not None and st.button("读取 RCM 控制目标", use_container_width=True):
        try:
            response = requests.post(
                f"{API_URL}/rcm/preview",
                files={"file": (rcm_file.name, rcm_file.getvalue(), rcm_file.type)},
                timeout=60,
            )
            if response.ok:
                st.session_state.rcm_objectives = response.json()["objectives"]
                st.session_state.analysis_results = None
                st.session_state.analysis_fingerprint = None
                st.session_state.export_fingerprint = None
                st.session_state.export_data = None
                st.success(f"已读取 {len(st.session_state.rcm_objectives)} 个控制目标。")
            else:
                st.error(_api_error(response))
        except requests.RequestException as exc:
            st.error(f"无法连接后端服务：{exc}")

tabs = st.tabs(["1 · 转写与校对", "2 · RCM 分析", "3 · 导出底稿"])

with tabs[0]:
    st.subheader("语音转写与说话人校对")
    if st.button("开始语音转写", disabled=audio_file is None, type="primary"):
        try:
            response = requests.post(
                f"{API_URL}/transcribe",
                files={"file": (audio_file.name, audio_file.getvalue(), audio_file.type)},
                timeout=60 * 60,
            )
            if response.ok:
                st.session_state.transcript_segments = response.json()["segments"]
                st.session_state.analysis_results = None
                st.session_state.analysis_fingerprint = None
                st.session_state.export_fingerprint = None
                st.session_state.export_data = None
            else:
                st.error(_api_error(response))
        except requests.RequestException as exc:
            st.error(f"无法完成语音转写：{exc}")

    segments = st.session_state.get("transcript_segments")
    if segments:
        speaker_ids = sorted({segment["speaker_id"] for segment in segments})
        st.markdown("**说话人全局映射**")
        speaker_mapping = {}
        columns = st.columns(min(3, len(speaker_ids)))
        for index, speaker_id in enumerate(speaker_ids):
            with columns[index % len(columns)]:
                speaker_mapping[speaker_id] = st.text_input(
                    speaker_id,
                    value=st.session_state.get(f"mapping_{speaker_id}", speaker_id),
                    key=f"mapping_{speaker_id}",
                )

        transcript_rows = [
            {
                "start": round(segment["start"], 2),
                "end": round(segment["end"], 2),
                "speaker": speaker_mapping[segment["speaker_id"]],
                "text": segment["text"],
            }
            for segment in segments
        ]
        edited = st.data_editor(
            pd.DataFrame(transcript_rows),
            use_container_width=True,
            hide_index=True,
            disabled=["start", "end"],
            num_rows="dynamic",
            key="transcript_editor",
            column_config={
                "start": st.column_config.NumberColumn("开始时间（秒）", format="%.2f"),
                "end": st.column_config.NumberColumn("结束时间（秒）", format="%.2f"),
                "speaker": st.column_config.TextColumn("说话人"),
                "text": st.column_config.TextColumn("逐字稿", width="large"),
            },
        )
        st.caption("可直接编辑说话人名称和逐字稿内容；时间戳用于审计引用。")
        st.session_state.edited_transcript_rows = edited.to_dict(orient="records")
        current_fingerprint = analysis_fingerprint(
            rcm_identity,
            st.session_state.edited_transcript_rows,
        )
        if (
            st.session_state.get("analysis_results")
            and st.session_state.get("analysis_fingerprint") != current_fingerprint
        ):
            st.session_state.analysis_results = None
            st.session_state.analysis_fingerprint = None
            st.session_state.export_fingerprint = None
            st.session_state.export_data = None
            st.warning("逐字稿已修改，之前的 RCM 分析结果已清除，请重新分析。")
        if audio_file is not None and st.session_state.edited_transcript_rows:
            play_options = [
                f"{_timestamp(row['start'])} · {row['speaker']} · {row['text'][:60]}"
                for row in st.session_state.edited_transcript_rows
            ]
            selected_index = st.selectbox("跳转到访谈片段", range(len(play_options)),
                                          format_func=lambda index: play_options[index])
            selected_row = st.session_state.edited_transcript_rows[selected_index]
            clip_identity = (
                audio_identity,
                round(float(selected_row["start"]), 3),
                round(float(selected_row["end"]), 3),
            )
            if st.button("播放选中访谈片段"):
                try:
                    response = requests.post(
                        f"{API_URL}/audio/segment",
                        files={"file": (audio_file.name, audio_file.getvalue(), audio_file.type)},
                        data={"start": clip_identity[1], "end": clip_identity[2]},
                        timeout=60 * 2,
                    )
                    if response.ok:
                        st.session_state.audio_clip_identity = clip_identity
                        st.session_state.audio_clip_data = response.content
                    else:
                        st.error(_api_error(response))
                except requests.RequestException as exc:
                    st.error(f"无法提取访谈片段：{exc}")
            if st.session_state.get("audio_clip_identity") == clip_identity:
                st.audio(st.session_state.audio_clip_data, format="audio/wav")
    else:
        st.info("请先上传录音并开始转写。语音模型从本地目录加载。")

with tabs[1]:
    st.subheader("RCM 智能对齐与缺陷识别")
    objectives = st.session_state.get("rcm_objectives", [])
    if objectives:
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "控制目标编号": item["objective_no"],
                        "Control objective": item["control_objective"],
                        "Key Procedure": item["key_procedure"],
                    }
                    for item in objectives
                ]
            ),
            use_container_width=True,
            hide_index=True,
        )
    else:
        st.info("请先在侧边栏上传并读取 RCM 工作簿。")

    edited_rows = st.session_state.get("edited_transcript_rows", [])
    can_analyze = bool(rcm_file and objectives and edited_rows)
    if st.button("开始智能分析", disabled=not can_analyze, type="primary"):
        transcript = "\n".join(
            f"[{_timestamp(row['start'])}-{_timestamp(row['end'])}] "
            f"{row['speaker']}: {row['text']}"
            for row in edited_rows
            if row.get("text")
        )
        try:
            response = requests.post(
                f"{API_URL}/analyze",
                files={"file": (rcm_file.name, rcm_file.getvalue(), rcm_file.type)},
                data={"transcript": transcript},
                timeout=60 * 5,
            )
            if response.ok:
                st.session_state.analysis_results = response.json()["results"]
                st.session_state.analysis_fingerprint = current_fingerprint
                st.session_state.export_fingerprint = None
                st.session_state.export_data = None
            else:
                st.error(_api_error(response))
        except requests.RequestException as exc:
            st.error(f"无法完成 RCM 分析：{exc}")

    results = st.session_state.get("analysis_results")
    if results:
        for result in results:
            with st.container(border=True):
                title = f"控制目标 {result['objective_no']}"
                if result["is_deficiency"]:
                    st.error(title + " · 发现内控缺陷")
                else:
                    st.success(title + " · 未发现明确缺陷")
                st.write("**实际控制活动：**", result["current_control_activities"])
                st.write("**控制频率：**", result["control_frequency"])
                st.write("**走访记录：**", result["walkthrough_document"])
                st.write("**控制差距：**", result["control_gap"])
                st.write("**缺陷：**", result["deficiency"])
                st.write("**访谈引用：**", result["reference"])

with tabs[2]:
    st.subheader("原版格式底稿导出")
    results = st.session_state.get("analysis_results")
    if rcm_file is None or not results:
        st.info("完成 RCM 分析后，可在此下载已回填的 Excel 底稿。")
    else:
        if st.button("生成更新后的 RCM 审计底稿"):
            try:
                response = requests.post(
                    f"{API_URL}/export",
                    files={"file": (rcm_file.name, rcm_file.getvalue(), rcm_file.type)},
                    data={"analysis": json.dumps({"results": results}, ensure_ascii=False)},
                    timeout=60 * 2,
                )
                if response.ok:
                    st.session_state.export_data = response.content
                    st.session_state.export_fingerprint = st.session_state.get(
                        "analysis_fingerprint"
                    )
                else:
                    st.error(_api_error(response))
            except requests.RequestException as exc:
                st.error(f"无法生成审计底稿：{exc}")
        if (
            st.session_state.get("export_data")
            and st.session_state.get("export_fingerprint")
            == st.session_state.get("analysis_fingerprint")
        ):
            st.download_button(
                "下载更新后的 RCM 审计底稿（Excel）",
                data=st.session_state.export_data,
                file_name="audit_workpaper.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                type="primary",
            )
