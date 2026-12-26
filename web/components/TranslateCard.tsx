"use client";

import { useState } from "react";
import type { Snippet } from "@/lib/storage-adapter";

export default function TranslateCard({
  snippet,
  busy,
  onSubmit,
}: {
  snippet: Snippet | null;
  busy: boolean;
  onSubmit: (text: string) => Promise<void>;
}) {
  const [text, setText] = useState("");

  const submit = async () => {
    if (!text.trim() || busy) return;
    await onSubmit(text.trim());
    setText("");
  };

  if (!snippet) {
    return (
      <div className="rounded-2xl border border-stone-200 bg-white p-8 text-center text-sm text-stone-500 shadow-sm">
        No snippets left to translate right now — check back soon or switch to
        cross-verification.
      </div>
    );
  }

  return (
    <div className="rounded-2xl border border-stone-200 bg-white p-6 shadow-sm">
      <div className="flex items-center justify-between">
        <span className="rounded-full bg-[var(--naija-green)]/10 px-3 py-1 text-xs font-medium text-[var(--naija-green)]">
          Translate → {snippet.language}
        </span>
        <span className="text-xs text-stone-400">
          {snippet.doc_id} · sentence {snippet.sentence_index}
        </span>
      </div>

      <blockquote className="mt-4 rounded-xl bg-stone-50 p-4 text-lg leading-relaxed">
        {snippet.source_text}
      </blockquote>

      <textarea
        value={text}
        onChange={(e) => setText(e.target.value)}
        rows={4}
        maxLength={2000}
        placeholder="Write your translation…"
        className="mt-4 w-full resize-none rounded-xl border border-stone-300 px-4 py-3 text-sm focus:border-[var(--naija-green)] focus:outline-none"
      />

      <div className="mt-3 flex items-center justify-between">
        <span className="text-xs text-stone-400">{text.length}/2000</span>
        <button
          onClick={() => void submit()}
          disabled={!text.trim() || busy}
          className="rounded-lg bg-[var(--naija-green)] px-5 py-2 text-sm font-medium text-white hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-40"
        >
          {busy ? "Submitting…" : "Submit translation"}
        </button>
      </div>
    </div>
  );
}
