/**
 * POST /api/pipeline — trigger the GitHub Actions pipeline (admin only).
 *
 * The caller proves admin status with an Appwrite JWT; we validate it
 * server-side against Appwrite and check the `admin` label before
 * dispatching `workflow_dispatch` on the pipeline workflow.
 *
 * Server-only env: GITHUB_DISPATCH_TOKEN (PAT with Actions: write),
 * GITHUB_REPOSITORY (owner/repo). Uses NEXT_PUBLIC_APPWRITE_* for validation.
 */
import { NextResponse } from "next/server";

export async function POST(req: Request) {
  const dispatchToken = process.env.GITHUB_DISPATCH_TOKEN;
  const repo = process.env.GITHUB_REPOSITORY;
  if (!dispatchToken || !repo) {
    return NextResponse.json(
      {
        triggered: false,
        message:
          "Server is missing GITHUB_DISPATCH_TOKEN / GITHUB_REPOSITORY — set them in the deployment env to enable this button.",
      },
      { status: 501 },
    );
  }

  let jwt: unknown;
  try {
    ({ jwt } = await req.json());
  } catch {
    return NextResponse.json({ triggered: false, message: "Invalid JSON body." }, { status: 400 });
  }
  if (typeof jwt !== "string" || !jwt) {
    return NextResponse.json({ triggered: false, message: "Missing jwt." }, { status: 400 });
  }

  const endpoint = (
    process.env.NEXT_PUBLIC_APPWRITE_ENDPOINT ?? "https://cloud.appwrite.io/v1"
  ).replace(/\/$/, "");
  const projectId = process.env.NEXT_PUBLIC_APPWRITE_PROJECT_ID ?? "";

  let labels: string[] = [];
  try {
    const accountRes = await fetch(`${endpoint}/account`, {
      headers: {
        "X-Appwrite-Project": projectId,
        "X-Appwrite-JWT": jwt,
      },
      cache: "no-store",
    });
    if (!accountRes.ok) {
      return NextResponse.json(
        { triggered: false, message: "Session could not be verified." },
        { status: 401 },
      );
    }
    const account = (await accountRes.json()) as { labels?: string[] };
    labels = account.labels ?? [];
  } catch {
    return NextResponse.json(
      { triggered: false, message: "Could not reach Appwrite to verify session." },
      { status: 502 },
    );
  }

  if (!labels.includes("admin")) {
    return NextResponse.json(
      { triggered: false, message: "Admin label required." },
      { status: 403 },
    );
  }

  try {
    const ghRes = await fetch(
      `https://api.github.com/repos/${repo}/actions/workflows/pipeline.yml/dispatches`,
      {
        method: "POST",
        headers: {
          Authorization: `Bearer ${dispatchToken}`,
          Accept: "application/vnd.github+json",
          "X-GitHub-Api-Version": "2022-11-28",
          "Content-Type": "application/json",
        },
        body: JSON.stringify({ ref: "main" }),
      },
    );
    if (!ghRes.ok) {
      const detail = await ghRes.text();
      return NextResponse.json(
        { triggered: false, message: `GitHub dispatch failed (${ghRes.status}): ${detail}` },
        { status: 502 },
      );
    }
  } catch (e) {
    return NextResponse.json(
      { triggered: false, message: `Could not reach GitHub: ${String(e)}` },
      { status: 502 },
    );
  }

  return NextResponse.json({
    triggered: true,
    message: "Pipeline triggered on GitHub Actions — check the Actions tab.",
  });
}
