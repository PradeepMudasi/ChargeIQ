import { createContext, useContext, useState, type ReactNode } from 'react';
import type { Ranking, RankingResponse, Simulation, Study } from './data';

type Assessment = { options: Ranking; result: RankingResponse };
type StudyRun = { request: Study; result: Simulation };
type Session = {
  assessment: Assessment | null;
  applyAssessment: (value: Assessment | null) => void;
  run: StudyRun | null;
  saveRun: (value: StudyRun) => void;
};

const PlanningContext = createContext<Session | null>(null);

export function PlanningProvider({ children }: { children: ReactNode }) {
  const [assessment, applyAssessment] = useState<Assessment | null>(null);
  const [run, saveRun] = useState<StudyRun | null>(null);
  return <PlanningContext.Provider value={{ assessment, applyAssessment, run, saveRun }}>{children}</PlanningContext.Provider>;
}

export function usePlanning() {
  const session = useContext(PlanningContext);
  if (!session) throw new Error('The planning session is unavailable.');
  return session;
}
