"use client";

import Link from "next/link";
import AuthGate, { useAuth } from "@/components/AuthGate";
import {
  storage,
  type PipelineStatus,
} from "@/lib/storage-adapter";
import type { SeedRow } from "@/lib/types";
import { useEffect, useRef, useState } from "react";

export default function AdminPage() {
  return (
    <AuthGate adminOnly>
      <AdminPanel />
    </AuthGate>
  );
}

function AdminPanel() {
  const { profile } = useAuth();
  const [status, setStatus] = useState<PipelineStatus | null>(null);
  const [seedText, setSeedText] = useState("");
  const [busy, setBusy] = useState(false);
  const [flash, setFlash] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  const refresh = async () => {
    setStatus(await storage.getPipelineStatus().catch(() => null));
  };

  useEffect(() => {
    void refresh();
  }, []);

  const showFlash = (msg: string) => {
    setFlash(msg);
    setTimeout(() => setFlash(null), 3500);
  };

  const uploadSeeds = async (text: string) => {
    const rows = parseSeedJsonl(text);
    if (rows.length === 0) {
      showFlash("No valid seed rows found (need doc_id, sentence_index, source_text, language).");
      return;
    }
    setBusy(true);
    try {
      const created = await storage.uploadSeeds(rows);
      showFlash(`Uploaded ${created}/${rows.length} seed snippets.`);
      setSeedText("");
      if (fileRef.current) fileRef.current.value = "";
      await refresh();
    } catch (e) {
      showFlash(String(e));
    } finally {
      setBusy(false);
    }
  };

  const runPipeline = async () => {
    setBusy(true);
    try {
      const res = await storage.triggerPipeline();
      showFlash(res.message);
    } catch (e) {
      showFlash(String(e));
    } finally {
      setBusy(false);
    }
  };

  const exportRaw = async () => {
    setBusy(true);
    try {
      const jsonl = await storage.exportRawJsonl();
      const blob = new Blob([jsonl + "\n"], { type: "application/x-ndjson" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `raw_export_${new Date().toISOString().slice(0, 10)}.jsonl`;
      a.click();
      URL.revokeObjectURL(url);
      showFlash("RAW export downloaded (append-only — feed it to the pipeline).");
    } catch (e) {
      showFlash(String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="mx-auto max-w-3xl px-4 py-10">
      <header className="flex items-center justify-between">
        <Link href="/" className="flex items-center gap-2">
          <span className="h-7 w-7 rounded-lg bg-[var(--naija-green)]" />
          <span className="font-semibold">NaijaCorpus Admin</span>
        </Link>
        <div className="flex items-center gap-3 text-sm">
          <span className="rounded-full bg-stone-100 px-3 py-1">{profile.name}</span>
          <Link href="/work" className="text-stone-500 hover:text-stone-800">
            Work view
          </Link>
        </div>
      </header>

      {flash && (
        <p className="mt-4 rounded-lg bg-stone-100 px-4 py-2 text-sm">{flash}</p>
      )}

      <section className="mt-8">
        <h2 className="text-lg font-semibold">Pipeline status</h2>
        <div className="mt-3 grid grid-cols-1 gap-4 sm:grid-cols-3">
          <StatCard label="Seed snippets" value={status?.snippets ?? null} />
          <StatCard label="RAW translations" value={status?.translations ?? null} />
          <StatCard label="RAW verifications" value={status?.verifications ?? null} />
        </div>
        <button
          onClick={() => void refresh()}
          className="mt-3 text-sm text-stone-500 hover:text-stone-800"
        >
          ↻ refresh
        </button>
      </section>

      <section className="mt-10">
        <h2 className="text-lg font-semibold">Run pipeline</h2>
        <p className="mt-1 text-sm text-stone-500">
          Triggers the GitHub Actions workflow: exports RAW from Appwrite, runs
          the pipeline, and publishes <code className="rounded bg-stone-100 px-1">proc_distr.jsonl</code>{" "}
          to HuggingFace. Runs also happen automatically every day.
        </p>
        <button
          onClick={() => void runPipeline()}
          disabled={busy}
          className="mt-3 rounded-lg bg-[var(--naija-green)] px-5 py-2 text-sm font-medium text-white hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-40"
        >
          {busy ? "Triggering…" : "Run pipeline now"}
        </button>
      </section>

      <section className="mt-10">
        <h2 className="text-lg font-semibold">Seed upload</h2>
        <p className="mt-1 text-sm text-stone-500">
          Paste or upload JSONL rows matching{" "}
          <code className="rounded bg-stone-100 px-1">data/seed/sample_seed.jsonl</code>:
          one object per line with <code>doc_id</code>, <code>sentence_index</code>,{" "}
          <code>source_text</code>, <code>language</code>.
        </p>
        <textarea
          value={seedText}
          onChange={(e) => setSeedText(e.target.value)}
          rows={6}
          placeholder={'{"doc_id":"...","sentence_index":0,"source_text":"...","language":"en"}'}
          className="mt-3 w-full resize-y rounded-xl border border-stone-300 px-4 py-3 font-mono text-xs focus:border-[var(--naija-green)] focus:outline-none"
        />
        <div className="mt-3 flex items-center gap-3">
          <button
            onClick={() => void uploadSeeds(seedText)}
            disabled={busy || !seedText.trim()}
            className="rounded-lg bg-[var(--naija-green)] px-5 py-2 text-sm font-medium text-white hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-40"
          >
            {busy ? "Uploading…" : "Upload seeds"}
          </button>
          <label className="cursor-pointer rounded-lg border border-stone-300 px-4 py-2 text-sm hover:border-stone-400">
            Choose .jsonl file
            <input
              ref={fileRef}
              type="file"
              accept=".jsonl,.json,.txt"
              className="hidden"
              onChange={async (e) => {
                const file = e.target.files?.[0];
                if (file) setSeedText(await file.text());
              }}
            />
          </label>
        </div>
      </section>

      <section className="mt-10">
        <h2 className="text-lg font-semibold">RAW export</h2>
        <p className="mt-1 text-sm text-stone-500">
          Download the append-only RAW tier as JSONL and run the offline
          pipeline:{" "}
          <code className="rounded bg-stone-100 px-1">
            python pipeline/src/run_pipeline.py --raw &lt;export&gt; --proc-out proc.jsonl --distr-out distr.jsonl
          </code>
        </p>
        <button
          onClick={() => void exportRaw()}
          disabled={busy}
          className="mt-3 rounded-lg border border-stone-300 px-5 py-2 text-sm font-medium hover:border-stone-400 disabled:opacity-40"
        >
          Download RAW export (JSONL)
        </button>
      </section>

      <footer className="mt-16 border-t border-stone-200 pt-6 text-xs text-stone-400">
        RAW is immutable: the portal only ever creates raw_events, never updates
        or deletes them.
      </footer>
    </main>
  );
}

function StatCard({ label, value }: { label: string; value: number | null }) {
  return (
    <div className="rounded-2xl border border-stone-200 bg-white p-6 shadow-sm">
      <div className="text-3xl font-bold text-[var(--naija-green)]">
        {value === null ? "—" : value.toLocaleString()}
      </div>
      <div className="mt-1 text-sm text-stone-500">{label}</div>
    </div>
  );
}

function parseSeedJsonl(text: string): SeedRow[] {
  const rows: SeedRow[] = [];
  for (const line of text.split("\n")) {
    const trimmed = line.trim();
    if (!trimmed) continue;
    try {
      const obj = JSON.parse(trimmed);
      if (
        typeof obj.doc_id === "string" &&
        Number.isInteger(obj.sentence_index) &&
        typeof obj.source_text === "string" &&
        typeof obj.language === "string"
      ) {
        rows.push({
          doc_id: obj.doc_id,
          sentence_index: obj.sentence_index,
          source_text: obj.source_text,
          language: obj.language,
        });
      }
    } catch {
      // skip malformed lines
    }
  }
  return rows;
}
