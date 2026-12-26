"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import {
  storage,
  type LeaderboardEntry,
  type PipelineStatus,
} from "@/lib/storage-adapter";

export default function LandingPage() {
  const [leaderboard, setLeaderboard] = useState<LeaderboardEntry[]>([]);
  const [status, setStatus] = useState<PipelineStatus | null>(null);

  useEffect(() => {
    void storage
      .fetchLeaderboard(10)
      .then(setLeaderboard)
      .catch(() => setLeaderboard([]));
    void storage
      .getPipelineStatus()
      .then(setStatus)
      .catch(() => setStatus(null));
  }, []);

  return (
    <main className="mx-auto max-w-5xl px-4 py-12">
      <header className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <span className="h-8 w-8 rounded-lg bg-[var(--naija-green)]" />
          <span className="font-semibold">NaijaCorpus</span>
        </div>
        <nav className="flex items-center gap-4 text-sm">
          <Link href="/work" className="hover:text-[var(--naija-green)]">
            Contribute
          </Link>
          <a
            href="https://github.com"
            target="_blank"
            rel="noreferrer"
            className="text-stone-500 hover:text-stone-800"
          >
            GitHub
          </a>
        </nav>
      </header>

      <section className="mt-16 max-w-2xl">
        <h1 className="text-4xl font-bold leading-tight sm:text-5xl">
          Building the open corpus for{" "}
          <span className="text-[var(--naija-green)]">Nigerian languages</span>,
          Pidgin &amp; Nigerian English.
        </h1>
        <p className="mt-4 text-stone-600">
          A community effort by NACOS National: translate academic snippets into
          your language, cross-verify other contributors&apos; work, and grow a
          dataset that is free for everyone — with every contribution verified by
          peers, not claimed by anyone.
        </p>
        <div className="mt-8 flex gap-3">
          <Link
            href="/work"
            className="rounded-lg bg-[var(--naija-green)] px-6 py-3 font-medium text-white hover:opacity-90"
          >
            Start contributing
          </Link>
          <Link
            href="/work"
            className="rounded-lg border border-stone-300 px-6 py-3 font-medium hover:border-stone-400"
          >
            Cross-verify data
          </Link>
        </div>
      </section>

      {status && (
        <section className="mt-16 grid grid-cols-1 gap-4 sm:grid-cols-3">
          <StatCard label="Seed sentences queued" value={status.snippets} />
          <StatCard label="Translations submitted" value={status.translations} />
          <StatCard label="Verifications cast" value={status.verifications} />
        </section>
      )}

      <section className="mt-16">
        <h2 className="text-xl font-semibold">Public leaderboard</h2>
        <p className="mt-1 text-sm text-stone-500">
          Top contributors this season. +10 points per translation, +2 per
          verification.
        </p>
        <div className="mt-4 overflow-hidden rounded-2xl border border-stone-200 bg-white shadow-sm">
          {leaderboard.length === 0 ? (
            <p className="p-8 text-center text-sm text-stone-500">
              No contributions yet — be the first!
            </p>
          ) : (
            <table className="w-full text-sm">
              <thead className="bg-stone-50 text-left text-xs uppercase text-stone-500">
                <tr>
                  <th className="px-6 py-3">#</th>
                  <th className="px-6 py-3">Contributor</th>
                  <th className="px-6 py-3">Chapter</th>
                  <th className="px-6 py-3">Zone</th>
                  <th className="px-6 py-3">Language</th>
                  <th className="px-6 py-3 text-right">Points</th>
                </tr>
              </thead>
              <tbody>
                {leaderboard.map((entry, i) => (
                  <tr key={i} className="border-t border-stone-100">
                    <td className="px-6 py-3 font-medium text-stone-400">{i + 1}</td>
                    <td className="px-6 py-3 font-medium">{entry.name}</td>
                    <td className="px-6 py-3">{entry.chapter}</td>
                    <td className="px-6 py-3">{entry.zone}</td>
                    <td className="px-6 py-3">{entry.primary_language}</td>
                    <td className="px-6 py-3 text-right font-semibold text-[var(--naija-green)]">
                      {entry.points}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </section>

      <footer className="mt-20 border-t border-stone-200 pt-6 text-xs text-stone-400">
        NaijaCorpus · NACOS National · RAW data is append-only and never edited;
        published datasets are peer-verified and PII-free.
      </footer>
    </main>
  );
}

function StatCard({ label, value }: { label: string; value: number }) {
  return (
    <div className="rounded-2xl border border-stone-200 bg-white p-6 shadow-sm">
      <div className="text-3xl font-bold text-[var(--naija-green)]">
        {value.toLocaleString()}
      </div>
      <div className="mt-1 text-sm text-stone-500">{label}</div>
    </div>
  );
}
