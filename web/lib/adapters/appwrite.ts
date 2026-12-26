/**
 * Appwrite adapter — the ONLY file in the app allowed to import the
 * `appwrite` SDK. Implements the StorageAdapter interface declared in
 * ../storage-adapter.ts.
 *
 * Collections (created by infra/appwrite/setup_collections.ts):
 *   raw_events     — append-only RAW tier (create + read for users; never updated/deleted)
 *   profiles       — one per user (id = userId), onboarding fields + points
 *   seed_snippets  — source sentences queued for translation
 *   proc_records   — PROC tier written by the Python pipeline (read-only here)
 */
import {
  Account,
  Client,
  Databases,
  ID,
  OAuthProvider,
  Permission,
  Query,
  Role,
} from "appwrite";
import type {
  ContributorProfile,
  EventType,
  RawEventPayload,
  SeedRow,
  Verdict,
} from "../types";
import type {
  AppSession,
  LeaderboardEntry,
  PipelineStatus,
  Snippet,
  StorageAdapter,
  VerifyTask,
} from "../storage-adapter";

const DB_ID = process.env.NEXT_PUBLIC_APPWRITE_DATABASE_ID ?? "naijacorpus";
const COLLECTIONS = {
  raw_events: "raw_events",
  profiles: "profiles",
  seed_snippets: "seed_snippets",
  proc_records: "proc_records",
} as const;

const TRANSLATION_POINTS = 10;
const VERIFICATION_POINTS = 2;
const VOTES_NEEDED = 3;

let client: Client | null = null;

function getClient(): Client {
  if (!client) {
    client = new Client()
      .setEndpoint(
        process.env.NEXT_PUBLIC_APPWRITE_ENDPOINT ?? "https://cloud.appwrite.io/v1",
      )
      .setProject(process.env.NEXT_PUBLIC_APPWRITE_PROJECT_ID ?? "");
  }
  return client;
}

function getAccount() {
  return new Account(getClient());
}

function getDatabases() {
  return new Databases(getClient());
}

async function listAllDocs(
  collectionId: string,
  queries: string[] = [],
): Promise<Record<string, any>[]> {
  const db = getDatabases();
  const out: Record<string, any>[] = [];
  let after: string | null = null;
  for (;;) {
    const batch: string[] = after ? [...queries, Query.cursorAfter(after)] : queries;
    const res = await db.listDocuments({
      databaseId: DB_ID,
      collectionId,
      queries: batch,
    });
    out.push(...res.documents);
    if (res.documents.length < 25) break;
    after = (res.documents[res.documents.length - 1].$id as string) ?? null;
  }
  return out;
}

function docToEvent(doc: Record<string, any>): EventTypeDoc {
  return {
    $id: doc.$id,
    event_type: doc.event_type as EventType,
    doc_id: doc.doc_id as string,
    sentence_index: doc.sentence_index as number,
    source_language: doc.source_language as string,
    target_language: doc.target_language as string,
    contributor_id: doc.contributor_id as string,
    chapter: doc.chapter as string,
    zone: doc.zone as string,
    primary_language: doc.primary_language as string,
    payload: JSON.parse((doc.payload as string) || "{}") as RawEventPayload,
    created_at: doc.created_at as string,
  };
}

type EventTypeDoc = {
  $id: string;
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
};

function key(doc_id: string, sentence_index: number): string {
  return `${doc_id}#${sentence_index}`;
}

async function translationId(text: string): Promise<string> {
  // Mirrors pipeline/src/consensus.py translation_id(): sha256(text)[:16]
  const digest = await crypto.subtle.digest(
    "SHA-256",
    new TextEncoder().encode(text.trim()),
  );
  return [...new Uint8Array(digest)]
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("")
    .slice(0, 16);
}

async function createRawEvent(
  userId: string,
  profile: ContributorProfile,
  event_type: EventType,
  doc_id: string,
  sentence_index: number,
  source_language: string,
  target_language: string,
  payload: RawEventPayload,
): Promise<void> {
  await getDatabases().createDocument({
    databaseId: DB_ID,
    collectionId: COLLECTIONS.raw_events,
    documentId: ID.unique(),
    data: {
      event_type,
      doc_id,
      sentence_index,
      source_language,
      target_language,
      contributor_id: userId,
      chapter: profile.chapter,
      zone: profile.zone,
      primary_language: profile.primary_language,
      payload: JSON.stringify(payload),
      created_at: new Date().toISOString(),
    },
    // RAW is append-only from the client: read for everyone authenticated,
    // never update/delete through the SDK.
    permissions: [Permission.read(Role.users())],
  });
  await addPoints(userId, event_type === "translation_submitted" ? TRANSLATION_POINTS : VERIFICATION_POINTS);
}

async function addPoints(userId: string, delta: number): Promise<void> {
  const db = getDatabases();
  const doc = await db.getDocument({
    databaseId: DB_ID,
    collectionId: COLLECTIONS.profiles,
    documentId: userId,
  });
  const points = (Number(doc.points) || 0) + delta;
  await db.updateDocument({
    databaseId: DB_ID,
    collectionId: COLLECTIONS.profiles,
    documentId: userId,
    data: { points },
    permissions: [Permission.read(Role.users()), Permission.update(Role.user(userId))],
  });
}

export const appwriteAdapter: StorageAdapter = {
  async ensureSession(): Promise<AppSession | null> {
    try {
      const account = await getAccount().get();
      return { userId: account.$id, name: account.name, labels: account.labels ?? [] };
    } catch {
      return null;
    }
  },

  async loginWithGoogle(): Promise<void> {
    await getAccount().createOAuth2Session(
      OAuthProvider.Google,
      `${window.location.origin}/work`,
      `${window.location.origin}/?auth=failed`,
    );
  },

  async logout(): Promise<void> {
    await getAccount().deleteSession("current");
  },

  isAdmin(session: AppSession): boolean {
    return session.labels.includes("admin");
  },

  async getProfile(userId): Promise<ContributorProfile | null> {
    try {
      const doc = await getDatabases().getDocument({
        databaseId: DB_ID,
        collectionId: COLLECTIONS.profiles,
        documentId: userId,
      });
      return {
        userId,
        name: doc.name as string,
        chapter: doc.chapter as string,
        zone: doc.zone as string,
        primary_language: doc.primary_language as string,
        role: (doc.role as string) === "admin" ? "admin" : "contributor",
        points: Number(doc.points) || 0,
      };
    } catch {
      return null;
    }
  },

  async createProfile({ session, chapter, zone, primary_language }) {
    const role: "admin" | "contributor" = this.isAdmin(session) ? "admin" : "contributor";
    await getDatabases().createDocument({
      databaseId: DB_ID,
      collectionId: COLLECTIONS.profiles,
      documentId: session.userId,
      data: {
        user_id: session.userId,
        name: session.name || "Contributor",
        chapter,
        zone,
        primary_language,
        role,
        points: 0,
      },
      permissions: [
        Permission.read(Role.users()),
        Permission.update(Role.user(session.userId)),
      ],
    });
    return {
      userId: session.userId,
      name: session.name || "Contributor",
      chapter,
      zone,
      primary_language,
      role,
      points: 0,
    };
  },

  async updatePoints(userId, delta) {
    await addPoints(userId, delta);
  },

  async fetchTranslateTask(userId): Promise<Snippet | null> {
    const [snippetDocs, eventDocs] = await Promise.all([
      listAllDocs(COLLECTIONS.seed_snippets, [Query.limit(100)]),
      listAllDocs(COLLECTIONS.raw_events, [
        Query.equal("event_type", "translation_submitted"),
        Query.limit(100),
      ]),
    ]);
    // (doc#sent) -> { translators: Set, count }
    const translated = new Map<string, { count: number; translators: Set<string> }>();
    for (const raw of eventDocs) {
      const ev = docToEvent(raw);
      const k = key(ev.doc_id, ev.sentence_index);
      const entry = translated.get(k) ?? { count: 0, translators: new Set<string>() };
      entry.count += 1;
      entry.translators.add(ev.contributor_id);
      translated.set(k, entry);
    }
    const pending = snippetDocs
      .map((doc) => ({
        id: doc.$id as string,
        doc_id: doc.doc_id as string,
        sentence_index: doc.sentence_index as number,
        source_text: doc.source_text as string,
        language: doc.language as string,
      }))
      .filter((s) => {
        const t = translated.get(key(s.doc_id, s.sentence_index));
        return !t || !t.translators.has(userId);
      })
      .sort((a, b) => {
        const ca = translated.get(key(a.doc_id, a.sentence_index))?.count ?? 0;
        const cb = translated.get(key(b.doc_id, b.sentence_index))?.count ?? 0;
        return ca - cb || a.doc_id.localeCompare(b.doc_id) || a.sentence_index - b.sentence_index;
      });
    return pending[0] ?? null;
  },

  async fetchVerifyTask(userId): Promise<VerifyTask | null> {
    const eventDocs = await listAllDocs(COLLECTIONS.raw_events, [Query.limit(100)]);
    type Group = {
      snippet: Snippet;
      translation: string;
      votes: { accurate: number; minor_error: number; inaccurate: number; total: number };
      voters: Set<string>;
    };
    const groups = new Map<string, Group>();
    for (const raw of eventDocs) {
      const ev = docToEvent(raw);
      if (ev.event_type !== "translation_submitted") continue;
      const text = (ev.payload.translation ?? "").trim();
      if (!text) continue;
      const translation_id = ev.payload.translation_id ?? (await translationId(text));
      const g = groups.get(translation_id) ?? {
        snippet: {
          id: `${ev.doc_id}:${ev.sentence_index}`,
          doc_id: ev.doc_id,
          sentence_index: ev.sentence_index,
          source_text: ev.payload.source_text ?? "",
          language: ev.target_language,
        },
        translation: text,
        votes: { accurate: 0, minor_error: 0, inaccurate: 0, total: 0 },
        voters: new Set<string>(),
      };
      if (!g.snippet.source_text && ev.payload.source_text) {
        g.snippet.source_text = ev.payload.source_text;
      }
      groups.set(translation_id, g);
    }
    for (const raw of eventDocs) {
      const ev = docToEvent(raw);
      if (ev.event_type !== "verification_submitted") continue;
      const g = ev.payload.translation_id ? groups.get(ev.payload.translation_id) : undefined;
      const verdict = ev.payload.verdict;
      if (!g || !verdict) continue;
      g.votes[verdict] += 1;
      g.votes.total += 1;
      g.voters.add(ev.contributor_id);
    }
    const candidates = [...groups.entries()]
      .filter(([, g]) => g.snippet.source_text && g.votes.total < VOTES_NEEDED && !g.voters.has(userId))
      .sort(([, a], [, b]) => a.votes.total - b.votes.total);
    const best = candidates[0];
    if (!best) return null;
    const [translation_id, g] = best;
    return {
      snippet: g.snippet,
      translation_id,
      translation: g.translation,
      votes: g.votes,
    };
  },

  async submitTranslation(userId, profile, snippet, text) {
    await createRawEvent(
      userId,
      profile,
      "translation_submitted",
      snippet.doc_id,
      snippet.sentence_index,
      snippet.language,
      profile.primary_language,
      { source_text: snippet.source_text, translation: text },
    );
  },

  async submitVerification(userId, profile, task, verdict, comment) {
    await createRawEvent(
      userId,
      profile,
      "verification_submitted",
      task.snippet.doc_id,
      task.snippet.sentence_index,
      task.snippet.language,
      profile.primary_language,
      { translation_id: task.translation_id, verdict, comment: comment || undefined },
    );
  },

  async fetchLeaderboard(limit = 20): Promise<LeaderboardEntry[]> {
    const docs = await listAllDocs(COLLECTIONS.profiles, [
      Query.orderDesc("points"),
      Query.limit(limit),
    ]);
    return docs.map((doc) => ({
      name: (doc.name as string) || "Contributor",
      chapter: (doc.chapter as string) || "",
      zone: (doc.zone as string) || "",
      primary_language: (doc.primary_language as string) || "",
      points: Number(doc.points) || 0,
    }));
  },

  async getPipelineStatus(): Promise<PipelineStatus> {
    const [snippets, translations, verifications] = await Promise.all([
      getDatabases()
        .listDocuments({ databaseId: DB_ID, collectionId: COLLECTIONS.seed_snippets, queries: [Query.limit(1)] })
        .then((r) => r.total),
      getDatabases()
        .listDocuments({ databaseId: DB_ID, collectionId: COLLECTIONS.raw_events, queries: [Query.equal("event_type", "translation_submitted")] })
        .then((r) => r.total),
      getDatabases()
        .listDocuments({ databaseId: DB_ID, collectionId: COLLECTIONS.raw_events, queries: [Query.equal("event_type", "verification_submitted")] })
        .then((r) => r.total),
    ]);
    return { snippets, translations, verifications };
  },

  async uploadSeeds(rows: SeedRow[]): Promise<number> {
    const db = getDatabases();
    let created = 0;
    for (const row of rows) {
      if (!row.doc_id || row.sentence_index == null || !row.source_text || !row.language) continue;
      await db.createDocument({
        databaseId: DB_ID,
        collectionId: COLLECTIONS.seed_snippets,
        documentId: ID.unique(),
        data: {
          doc_id: row.doc_id,
          sentence_index: Number(row.sentence_index),
          source_text: row.source_text,
          language: row.language,
        },
        permissions: [Permission.read(Role.users())],
      });
      created += 1;
    }
    return created;
  },

  async exportRawJsonl(): Promise<string> {
    const docs = await listAllDocs(COLLECTIONS.raw_events);
    return docs
      .map((doc) => {
        const ev = docToEvent(doc);
        const { $id, ...rest } = ev;
        return JSON.stringify({ id: $id, ...rest });
      })
      .join("\n");
  },

  async triggerPipeline() {
    const { jwt } = await getAccount().createJWT();
    const res = await fetch("/api/pipeline", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ jwt }),
    });
    const body = (await res.json().catch(() => ({}))) as { message?: string };
    return {
      triggered: res.ok && body.message !== undefined,
      message: body.message ?? `Request failed (HTTP ${res.status}).`,
    };
  },
};
