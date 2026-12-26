"use client";

import Link from "next/link";
import AuthGate, { useAuth } from "@/components/AuthGate";
import TranslateCard from "@/components/TranslateCard";
import VerifyCard from "@/components/VerifyCard";
import { storage, type Snippet, type VerifyTask } from "@/lib/storage-adapter";
import type { Verdict } from "@/lib/types";
import { useEffect, useState } from "react";

type Mode = "translate" | "verify";

export default function WorkPage() {
  return (
    <AuthGate>
      <WorkLoop />
    </AuthGate>
  );
}

function WorkLoop() {
  const { profile } = useAuth();
  const [mode, setMode] = useState<Mode>("translate");
  const [snippet, setSnippet] = useState<Snippet | null>(null);
  const [task, setTask] = useState<VerifyTask | null>(null);
  const [busy, setBusy] = useState(false);
  const [flash, setFlash] = useState<string | null>(null);
  const [points, setPoints] = useState(profile.points);

  const loadTranslate = async () => {
    setSnippet(null);
    setSnippet(await storage.fetchTranslateTask(profile.userId));
  };
  const loadVerify = async () => {
    setTask(null);
    setTask(await storage.fetchVerifyTask(profile.userId));
  };

  useEffect(() => {
    if (mode === "translate") void loadTranslate();
    else void loadVerify();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mode]);

  const showFlash = (msg: string) => {
    setFlash(msg);
    setTimeout(() => setFlash(null), 2500);
  };

  const submitTranslation = async (text: string) => {
    if (!snippet) return;
    setBusy(true);
    try {
      await storage.submitTranslation(profile.userId, profile, snippet, text);
      setPoints((p) => p + 10);
      showFlash("+10 points — translation submitted!");
      await loadTranslate();
    } catch (e) {
      showFlash(String(e));
    } finally {
      setBusy(false);
    }
  };

  const submitVerdict = async (verdict: Verdict, comment?: string) => {
    if (!task) return;
    setBusy(true);
    try {
      await storage.submitVerification(profile.userId, profile, task, verdict, comment);
      setPoints((p) => p + 2);
      showFlash("+2 points — verification recorded!");
      await loadVerify();
    } catch (e) {
      showFlash(String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="mx-auto max-w-2xl px-4 py-10">
      <header className="flex items-center justify-between">
        <Link href="/" className="flex items-center gap-2">
          <span className="h-7 w-7 rounded-lg bg-[var(--naija-green)]" />
          <span className="font-semibold">NaijaCorpus</span>
        </Link>
        <div className="flex items-center gap-3 text-sm">
          <span className="rounded-full bg-stone-100 px-3 py-1 font-medium">
            {points} pts
          </span>
          <button
            onClick={() => void storage.logout()}
            className="text-stone-500 hover:text-stone-800"
          >
            Sign out
          </button>
        </div>
      </header>

      <div className="mt-8 grid grid-cols-2 gap-2 rounded-xl bg-stone-100 p-1">
        <ModeButton active={mode === "translate"} onClick={() => setMode("translate")}>
          Translate
        </ModeButton>
        <ModeButton active={mode === "verify"} onClick={() => setMode("verify")}>
          Cross-Verify
        </ModeButton>
      </div>

      {flash && (
        <p className="mt-4 rounded-lg bg-[var(--naija-green)]/10 px-4 py-2 text-center text-sm font-medium text-[var(--naija-green)]">
          {flash}
        </p>
      )}

      <div className="mt-6">
        {mode === "translate" ? (
          <TranslateCard snippet={snippet} busy={busy} onSubmit={submitTranslation} />
        ) : (
          <VerifyCard task={task} busy={busy} onVerdict={submitVerdict} />
        )}
      </div>

      <p className="mt-6 text-center text-xs text-stone-400">
        2-action loop: translate a snippet, then cross-verify someone else&apos;s
        work. Your profile: {profile.chapter} · {profile.zone} ·{" "}
        {profile.primary_language}
      </p>
    </main>
  );
}

function ModeButton({
  active,
  onClick,
  children,
}: {
  active: boolean;
  onClick: () => void;
  children: React.ReactNode;
}) {
  return (
    <button
      onClick={onClick}
      className={`rounded-lg px-4 py-2 text-sm font-medium transition ${
        active ? "bg-white shadow-sm" : "text-stone-500 hover:text-stone-800"
      }`}
    >
      {children}
    </button>
  );
}
