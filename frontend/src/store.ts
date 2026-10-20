import { create } from "zustand";

import type {
  AudioSource,
  RCMObjective,
  RCMRootAnalysis,
  SpeakerMatch,
  TranscriptionJob,
  TranscriptSegment,
} from "./types";

interface AuditState {
  currentStep: number;
  demoMode: boolean;
  audioSources: AudioSource[];
  rcmFile: File | null;
  objectives: RCMObjective[];
  segments: TranscriptSegment[];
  speakerNames: Record<string, string>;
  speakerMatches: SpeakerMatch[];
  analysis: RCMRootAnalysis | null;
  confirmedObjectiveNos: string[];
  job: TranscriptionJob | null;
  error: string | null;
  setCurrentStep: (step: number) => void;
  setDemoMode: (enabled: boolean) => void;
  setAudioSources: (sources: AudioSource[]) => void;
  removeAudioSource: (sourceId: string) => void;
  startNewRound: () => void;
  setRCMFile: (file: File | null) => void;
  setObjectives: (objectives: RCMObjective[]) => void;
  setSegments: (segments: TranscriptSegment[]) => void;
  setSpeakerName: (speakerId: string, name: string) => void;
  setSpeakerMatches: (matches: SpeakerMatch[]) => void;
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
  currentStep: 1,
  demoMode: false,
  audioSources: [],
  rcmFile: null,
  objectives: [],
  segments: [],
  speakerNames: {},
  speakerMatches: [],
  analysis: null,
  confirmedObjectiveNos: [],
  job: null,
  error: null,
  setCurrentStep: (currentStep) => set({ currentStep }),
  setDemoMode: (demoMode) => set({ demoMode }),
  setAudioSources: (audioSources) =>
    set({
      demoMode: false,
      audioSources,
      segments: [],
      speakerNames: {},
      speakerMatches: [],
      job: null,
      error: null,
      ...invalidatedAnalysis,
    }),
  removeAudioSource: (sourceId) =>
    set((state) => {
      const segments = state.segments.filter((segment) => segment.source_id !== sourceId);
      const speakerIds = new Set(segments.map((segment) => segment.speaker_id));
      return {
        audioSources: state.audioSources.filter((source) => source.source_id !== sourceId),
        segments,
        speakerNames: Object.fromEntries(
          Object.entries(state.speakerNames).filter(([speakerId]) => speakerIds.has(speakerId)),
        ),
        speakerMatches: state.speakerMatches.filter((match) => speakerIds.has(match.speaker_id)),
        ...invalidatedAnalysis,
      };
    }),
  startNewRound: () =>
    set({
      demoMode: false,
      audioSources: [],
      rcmFile: null,
      objectives: [],
      segments: [],
      speakerNames: {},
      speakerMatches: [],
      job: null,
      error: null,
      ...invalidatedAnalysis,
    }),
  setRCMFile: (rcmFile) =>
    set({
      demoMode: false,
      rcmFile,
      objectives: [],
      error: null,
      ...invalidatedAnalysis,
    }),
  setObjectives: (objectives) => set({ objectives, ...invalidatedAnalysis }),
  setSegments: (segments) =>
    set((state) => {
      const labels = new Map(
        segments.map((segment) => [segment.speaker_id, segment.speaker_label ?? segment.speaker_id]),
      );
      return {
        segments,
        speakerNames: Object.fromEntries(
          [...new Set(segments.map((segment) => segment.speaker_id))].map((speakerId) => [
            speakerId,
            state.speakerNames[speakerId] ?? labels.get(speakerId) ?? speakerId,
          ]),
        ),
        ...(state.demoMode ? {} : invalidatedAnalysis),
      };
    }),
  setSpeakerName: (speakerId, name) =>
    set((state) => ({
      speakerNames: { ...state.speakerNames, [speakerId]: name },
      ...(state.demoMode ? {} : invalidatedAnalysis),
    })),
  setSpeakerMatches: (speakerMatches) => set({ speakerMatches }),
  editSegment: (index, text) =>
    set((state) => ({
      segments: state.segments.map((segment, currentIndex) =>
        currentIndex === index ? { ...segment, text } : segment,
      ),
      ...(state.demoMode ? {} : invalidatedAnalysis),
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
