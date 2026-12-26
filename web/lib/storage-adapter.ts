/**
 * Backend-agnostic storage interface. The ONLY place that decides which
 * backend is used — UI components and business logic import `storage` from
 * here and must never import from ./adapters/* directly.
 */
import type {
  AccuracyTier,
  ContributorProfile,
  ContributorRole,
  EventType,
  RawEvent,
  SeedRow,
  Verdict,
} from "./types";
import { appwriteAdapter } from "./adapters/appwrite";

export type { AccuracyTier, ContributorProfile, ContributorRole, EventType, RawEvent, SeedRow, Verdict };
export type { LanguageStat, OverviewStats, PipelineStatus, UserStats };

export interface AppSession {
  userId: string;
  name: string;
  labels: string[];
}

export interface Snippet {
  id: string;
  doc_id: string;
  sentence_index: number;
  source_text: string;
  language: string;
}

export interface VerifyTask {
  snippet: Snippet;
  translation_id: string;
  translation: string;
  votes: { accurate: number; minor_error: number; inaccurate: number; total: number };
}

export interface LeaderboardEntry {
  name: string;
  chapter: string;
  zone: string;
  primary_language: string;
  points: number;
}

export interface PipelineStatus {
  snippets: number;
  translations: number;
  verifications: number;
}

export interface UserStats {
  contributions: number;
  reviews: number;
  approved: number;
}

export interface LanguageStat {
  language: string;
  translations: number;
  reviewed: number;
}

export interface OverviewStats {
  user: UserStats;
  languages: LanguageStat[];
}

export interface StorageAdapter {
  // Auth + onboarding
  ensureSession(): Promise<AppSession | null>;
  loginWithGoogle(): Promise<void>;
  logout(): Promise<void>;
  isAdmin(session: AppSession): boolean;
  getProfile(userId: string): Promise<ContributorProfile | null>;
  createProfile(input: {
    session: AppSession;
    chapter: string;
    zone: string;
    primary_language: string;
  }): Promise<ContributorProfile>;
  updatePoints(userId: string, delta: number): Promise<void>;

  // 2-action work loop
  fetchTranslateTask(userId: string): Promise<Snippet | null>;
  fetchTranslateQueue(userId: string, limit?: number): Promise<Snippet[]>;
  fetchVerifyTask(userId: string): Promise<VerifyTask | null>;
  fetchVerifyQueue(userId: string, limit?: number): Promise<VerifyTask[]>;
  submitTranslation(
    userId: string,
    profile: ContributorProfile,
    snippet: Snippet,
    text: string,
  ): Promise<void>;
  submitVerification(
    userId: string,
    profile: ContributorProfile,
    task: VerifyTask,
    verdict: Verdict,
    comment?: string,
  ): Promise<void>;

  // Public + admin
  fetchLeaderboard(limit?: number): Promise<LeaderboardEntry[]>;
  getPipelineStatus(): Promise<PipelineStatus>;
  getOverviewStats(userId: string): Promise<OverviewStats>;
  uploadSeeds(rows: SeedRow[]): Promise<number>;
  exportRawJsonl(): Promise<string>;
  triggerPipeline(): Promise<{ triggered: boolean; message: string }>;
}

// To swap backends, replace this single binding. UI code never changes.
export const storage: StorageAdapter = appwriteAdapter;
