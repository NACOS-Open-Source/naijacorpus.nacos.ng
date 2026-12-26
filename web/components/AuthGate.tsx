"use client";

import Link from "next/link";
import { createContext, useContext, useEffect, useState } from "react";
import {
  storage,
  type AppSession,
  type ContributorProfile,
} from "@/lib/storage-adapter";

const ZONES = [
  "North Central",
  "North East",
  "North West",
  "South East",
  "South South",
  "South West",
];

const LANGUAGES = [
  "Nigerian English",
  "Nigerian Pidgin",
  "Hausa",
  "Yoruba",
  "Igbo",
  "Fulfulde",
  "Tiv",
  "Efik",
  "Ibibio",
  "Kanuri",
  "Urhobo",
  "Ijaw",
  "Idoma",
  "Igala",
  "Annang",
];

const CHAPTERS = [
  "UNILAG",
  "UNIBEN",
  "FUTA",
  "FUTO",
  "ABU",
  "UNN",
  "UI",
  "UNILORIN",
  "OAU",
  "UNIMAID",
  "BUK",
  "UNIZIK",
];

type AuthState = {
  session: AppSession;
  profile: ContributorProfile;
};

const AuthCtx = createContext<AuthState | null>(null);

export function useAuth(): AuthState {
  const ctx = useContext(AuthCtx);
  if (!ctx) throw new Error("useAuth must be used within <AuthGate>");
  return ctx;
}

type View = "loading" | "login" | "onboarding" | "ready" | "denied";

export default function AuthGate({
  children,
  adminOnly = false,
}: {
  children: React.ReactNode;
  adminOnly?: boolean;
}) {
  const [view, setView] = useState<View>("loading");
  const [auth, setAuth] = useState<AuthState | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = async () => {
    setError(null);
    try {
      const session = await storage.ensureSession();
      if (!session) {
        setView("login");
        return;
      }
      const profile = await storage.getProfile(session.userId);
      if (!profile) {
        setAuth({ session, profile: null as unknown as ContributorProfile });
        setView("onboarding");
        return;
      }
      if (adminOnly && profile.role !== "admin") {
        setAuth({ session, profile });
        setView("denied");
        return;
      }
      setAuth({ session, profile });
      setView("ready");
    } catch (e) {
      setError(String(e));
      setView("login");
    }
  };

  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  if (view === "loading") {
    return (
      <div className="flex min-h-[60vh] items-center justify-center text-stone-500">
        Loading…
      </div>
    );
  }

  if (view === "login") {
    return (
      <div className="mx-auto mt-24 max-w-sm rounded-2xl border border-stone-200 bg-white p-8 text-center shadow-sm">
        <h1 className="text-xl font-semibold">Sign in to NaijaCorpus</h1>
        <p className="mt-2 text-sm text-stone-500">
          Contribute to Nigerian language datasets with your Google account.
        </p>
        <button
          onClick={() => void storage.loginWithGoogle()}
          className="mt-6 w-full rounded-lg bg-[var(--naija-green)] px-4 py-2.5 font-medium text-white hover:opacity-90"
        >
          Continue with Google
        </button>
        {error && <p className="mt-4 text-xs text-red-600">{error}</p>}
      </div>
    );
  }

  if (view === "onboarding" && auth) {
    return <OnboardingModal session={auth.session} onDone={(p) => { setAuth({ session: auth.session, profile: p }); setView("ready"); }} />;
  }

  if (view === "denied") {
    return (
      <div className="mx-auto mt-24 max-w-sm rounded-2xl border border-stone-200 bg-white p-8 text-center shadow-sm">
        <h1 className="text-xl font-semibold">Admin access required</h1>
        <p className="mt-2 text-sm text-stone-500">
          Ask a NACOS National maintainer to add the <code className="rounded bg-stone-100 px-1">admin</code> auth
          label to your account.
        </p>
        <button onClick={() => void storage.logout()} className="mt-6 text-sm text-stone-500 hover:text-stone-800">
          Sign out
        </button>
      </div>
    );
  }

  return <AuthCtx.Provider value={auth}>{children}</AuthCtx.Provider>;
}

function OnboardingModal({
  session,
  onDone,
}: {
  session: AppSession;
  onDone: (profile: ContributorProfile) => void;
}) {
  const [chapter, setChapter] = useState("");
  const [zone, setZone] = useState("");
  const [primaryLanguage, setPrimaryLanguage] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const valid = chapter.trim() && zone && primaryLanguage;

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!valid || busy) return;
    setBusy(true);
    setError(null);
    try {
      const profile = await storage.createProfile({
        session,
        chapter: chapter.trim(),
        zone,
        primary_language: primaryLanguage,
      });
      onDone(profile);
    } catch (e) {
      setError(String(e));
      setBusy(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-stone-900/40 p-4">
      <form
        onSubmit={submit}
        className="w-full max-w-md rounded-2xl bg-white p-6 shadow-xl"
      >
        <h2 className="text-lg font-semibold">Welcome, {session.name || "contributor"}!</h2>
        <p className="mt-1 text-sm text-stone-500">
          One-time setup — tell us where you&apos;re from so contributions can be
          tracked by chapter and zone.
        </p>

        <label className="mt-5 block text-sm font-medium">
          NACOS Chapter
          <input
            list="chapters"
            value={chapter}
            onChange={(e) => setChapter(e.target.value)}
            placeholder="e.g. UNILAG"
            className="mt-1 w-full rounded-lg border border-stone-300 px-3 py-2 text-sm focus:border-[var(--naija-green)] focus:outline-none"
          />
        </label>
        <datalist id="chapters">
          {CHAPTERS.map((c) => (
            <option key={c} value={c} />
          ))}
        </datalist>

        <label className="mt-4 block text-sm font-medium">
          Zone
          <select
            value={zone}
            onChange={(e) => setZone(e.target.value)}
            className="mt-1 w-full rounded-lg border border-stone-300 px-3 py-2 text-sm focus:border-[var(--naija-green)] focus:outline-none"
          >
            <option value="">Select zone…</option>
            {ZONES.map((z) => (
              <option key={z} value={z}>
                {z}
              </option>
            ))}
          </select>
        </label>

        <label className="mt-4 block text-sm font-medium">
          Primary language
          <select
            value={primaryLanguage}
            onChange={(e) => setPrimaryLanguage(e.target.value)}
            className="mt-1 w-full rounded-lg border border-stone-300 px-3 py-2 text-sm focus:border-[var(--naija-green)] focus:outline-none"
          >
            <option value="">Select language…</option>
            {LANGUAGES.map((l) => (
              <option key={l} value={l}>
                {l}
              </option>
            ))}
          </select>
        </label>

        {error && <p className="mt-3 text-xs text-red-600">{error}</p>}

        <button
          type="submit"
          disabled={!valid || busy}
          className="mt-6 w-full rounded-lg bg-[var(--naija-green)] px-4 py-2.5 font-medium text-white hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-40"
        >
          {busy ? "Saving…" : "Start contributing"}
        </button>
        <p className="mt-3 text-center text-xs text-stone-400">
          <Link href="/" className="hover:text-stone-600">
            Back to home
          </Link>
        </p>
      </form>
    </div>
  );
}
