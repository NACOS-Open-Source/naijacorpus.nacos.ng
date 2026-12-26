/**
 * Shared TypeScript types — mirrors of the JSON Schemas in /schemas.
 * Keep in sync: raw_event.schema.json, proc_record.schema.json, proc_distr.schema.json
 */

// ---- RAW tier (append-only) ----

export type EventType = "translation_submitted" | "verification_submitted";

export type Verdict = "accurate" | "minor_error" | "inaccurate";

export interface RawEventPayload {
  source_text?: string;
  translation?: string;
  translation_id?: string;
  verdict?: Verdict;
  comment?: string;
}

export interface RawEvent {
  id: string;
  event_type: EventType;
  doc_id: string;
  sentence_index: number;
  source_language: string;
  target_language: string;
  contributor_id: string;
  chapter?: string;
  zone?: string;
  primary_language?: string;
  payload: RawEventPayload;
  created_at: string;
  client_meta?: Record<string, unknown>;
}

// ---- PROC tier (pipeline output) ----

export type AccuracyTier = "gold" | "silver" | "bronze" | "contested" | "unverified";

export interface VoteTally {
  accurate: number;
  minor_error: number;
  inaccurate: number;
  total: number;
}

export interface ProcTranslation {
  translation_id: string;
  text: string;
  votes: VoteTally;
  agreement_ratio: number;
  accuracy_tier: AccuracyTier;
  gemma_score: number | null;
  slide_score: number | null;
}

export interface ProcRecord {
  doc_id: string;
  sentence_index: number;
  source_text: string;
  language?: string;
  translations: ProcTranslation[];
  computed_at: string;
}

// ---- PROC_DISTR tier (public, PII-free) ----

export interface ProcDistr {
  doc_id: string;
  sentence_index: number;
  source_text: string;
  language?: string;
  translation: string;
  agreement_ratio: number;
  accuracy_tier: AccuracyTier;
  gemma_score: number | null;
  slide_score: number | null;
}

// ---- Seed + contributor ----

export interface SeedRow {
  doc_id: string;
  sentence_index: number;
  source_text: string;
  language: string;
}

export type ContributorRole = "admin" | "contributor";

export interface ContributorProfile {
  userId: string;
  name: string;
  chapter: string;
  zone: string;
  primary_language: string;
  role: ContributorRole;
  points: number;
}
