"use client";

import { useState } from "react";
import type { Verdict } from "@/lib/types";
import type { VerifyTask } from "@/lib/storage-adapter";

const OPTIONS: { verdict: Verdict; label: string; classes: string }[] = [
  {
    verdict: "accurate",
    label: "Accurate",
    classes: "bg-[var(--naija-green)] hover:opacity-90 text-white",
  },
  {
    verdict: "minor_error",
    label: "Minor Error",
    classes: "bg-amber-500 hover:opacity-90 text-white",
  },
  {
    verdict: "inaccurate",
    label: "Inaccurate",
    classes: "bg-red-600 hover:opacity-90 text-white",
  },
];

export default function VerifyCard({
  task,
  busy,
  onVerdict,
}: {
  task: VerifyTask | null;
  busy: boolean;
  onVerdict: (verdict: Verdict, comment?: string) => Promise<void>;
}) {
  const [showComment, setShowComment] = useState(false);
  const [comment, setComment] = useState("");

  const vote = async (verdict: Verdict) => {
    if (busy) return;
    await onVerdict(verdict, showComment ? comment.trim() || undefined : undefined);
    setShowComment(false);
    setComment("");
  };

  if (!task) {
    return (
      <div className="rounded-2xl border border-stone-200 bg-white p-8 text-center text-sm text-stone-500 shadow-sm">
        Nothing to verify right now — submit translations first, or check back
        soon.
      </div>
    );
  }

  return (
    <div className="rounded-2xl border border-stone-200 bg-white p-6 shadow-sm">
      <div className="flex items-center justify-between">
        <span className="rounded-full bg-amber-500/10 px-3 py-1 text-xs font-medium text-amber-600">
          Cross-verify
        </span>
        <span className="text-xs text-stone-400">
          {task.snippet.doc_id} · sentence {task.snippet.sentence_index}
        </span>
      </div>

      <blockquote className="mt-4 rounded-xl bg-stone-50 p-4 text-sm leading-relaxed text-stone-600">
        {task.snippet.source_text}
      </blockquote>

      <p className="mt-3 text-lg leading-relaxed">{task.translation}</p>

      <div className="mt-4 flex gap-2">
        {OPTIONS.map((opt) => (
          <button
            key={opt.verdict}
            onClick={() => void vote(opt.verdict)}
            disabled={busy}
            className={`flex-1 rounded-lg px-4 py-2.5 text-sm font-medium transition disabled:cursor-not-allowed disabled:opacity-40 ${opt.classes}`}
          >
            {opt.label}
          </button>
        ))}
      </div>

      {showComment ? (
        <textarea
          value={comment}
          onChange={(e) => setComment(e.target.value)}
          rows={2}
          maxLength={500}
          placeholder="Optional note about your verdict…"
          className="mt-3 w-full resize-none rounded-xl border border-stone-300 px-4 py-3 text-sm focus:border-[var(--naija-green)] focus:outline-none"
        />
      ) : (
        <button
          onClick={() => setShowComment(true)}
          className="mt-3 text-xs text-stone-400 hover:text-stone-600"
        >
          + add a note
        </button>
      )}

      <p className="mt-3 text-xs text-stone-400">
        {task.votes.total}/3 verifications so far
      </p>
    </div>
  );
}
