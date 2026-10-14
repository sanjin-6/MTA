import { create } from "zustand";

import type {
  RCMObjective,
  RCMRootAnalysis,
  TranscriptionJob,
  TranscriptSegment,
} from "./types";

interface AuditState {
  audioFile: File | null;
  rcmFile: File | null;
  objectives: RCMObjective[];
  segments: TranscriptSegment[];
  speakerNames: Record<string, string>;
  analysis: RCMRootAnalysis | null;
  confirmedObjectiveNos: string[];
  job: TranscriptionJob | null;
  error: string | null;
  setAudioFile: (file: File | null) => void;
  setRCMFile: (file: File | null) => void;
  setObjectives: (objectives: RCMObjective[]) => void;
  setSegments: (segments: TranscriptSegment[]) => void;
  setSpeakerName: (speakerId: string, name: string) => void;
  editSegment: (index: number, text: string) => void;
  setJob: (job: TranscriptionJob | null) => void;
  setAnalysis: (analysis: RCMRootAnalysis | null) => void;
  updateAnalysis: (objectiveNo: string, update: Partial<RCMRootAnalysis["results"][number]>) => void;
  toggleConfirmed: (objectiveNo: string) => void;
  setError: (error: string | null) => void;
}

const invalidatedAnalysis = {
  analysis: null,
  confirmedObjectiveNos: [],
};

export const useAuditStore = create<AuditState>()((set) => ({
  audioFile: null,
  rcmFile: null,
  objectives: [],
  segments: [],
  speakerNames: {},
  analysis: null,
  confirmedObjectiveNos: [],
  job: null,
  error: null,
  setAudioFile: (audioFile) =>
    set({
      audioFile,
      segments: [],
      speakerNames: {},
      job: null,
      error: null,
      ...invalidatedAnalysis,
    }),
  setRCMFile: (rcmFile) =>
    set({
      rcmFile,
      objectives: [],
      error: null,
      ...invalidatedAnalysis,
    }),
  setObjectives: (objectives) => set({ objectives, ...invalidatedAnalysis }),
  setSegments: (segments) =>
    set((state) => ({
      segments,
      speakerNames: Object.fromEntries(
        [...new Set(segments.map((segment) => segment.speaker_id))].map((speakerId) => [
          speakerId,
          state.speakerNames[speakerId] ?? speakerId,
        ]),
      ),
      ...invalidatedAnalysis,
    })),
  setSpeakerName: (speakerId, name) =>
    set((state) => ({
      speakerNames: { ...state.speakerNames, [speakerId]: name },
      ...invalidatedAnalysis,
    })),
  editSegment: (index, text) =>
    set((state) => ({
      segments: state.segments.map((segment, currentIndex) =>
        currentIndex === index ? { ...segment, text } : segment,
      ),
      ...invalidatedAnalysis,
    })),
  setJob: (job) => set({ job }),
  setAnalysis: (analysis) =>
    set({ analysis, confirmedObjectiveNos: [] }),
  updateAnalysis: (objectiveNo, update) =>
    set((state) => ({
      analysis: state.analysis
        ? {
            results: state.analysis.results.map((result) =>
              result.objective_no === objectiveNo ? { ...result, ...update } : result,
            ),
          }
        : null,
      confirmedObjectiveNos: state.confirmedObjectiveNos.filter(
        (confirmed) => confirmed !== objectiveNo,
      ),
    })),
  toggleConfirmed: (objectiveNo) =>
    set((state) => ({
      confirmedObjectiveNos: state.confirmedObjectiveNos.includes(objectiveNo)
        ? state.confirmedObjectiveNos.filter((item) => item !== objectiveNo)
        : [...state.confirmedObjectiveNos, objectiveNo],
    })),
  setError: (error) => set({ error }),
}));
