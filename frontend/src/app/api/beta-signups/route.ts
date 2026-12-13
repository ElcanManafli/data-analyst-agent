import { NextResponse } from "next/server";
import { db } from "@/lib/db";
import { betaSignups } from "@/lib/db/schema";

export async function POST(request: Request) {
  const contentLength = Number(request.headers.get("content-length") || 0);
  if (contentLength > 2048) {
    return NextResponse.json({ error: "Request is too large." }, { status: 413 });
  }

  let body: unknown;
  try {
    const rawBody = await request.text();
    if (rawBody.length > 2048) {
      return NextResponse.json({ error: "Request is too large." }, { status: 413 });
    }
    body = JSON.parse(rawBody);
  } catch {
    return NextResponse.json({ error: "Enter a valid email address." }, { status: 400 });
  }

  if (!body || typeof body !== "object" || Array.isArray(body)) {
    return NextResponse.json({ error: "Enter a valid email address." }, { status: 400 });
  }

  const { email, website } = body as { email?: unknown; website?: unknown };
  if (typeof website === "string" && website.trim()) {
    return NextResponse.json({ ok: true });
  }
  if (typeof email !== "string" || email.length > 254) {
    return NextResponse.json({ error: "Enter a valid email address." }, { status: 400 });
  }

  const normalizedEmail = email.trim().toLowerCase();
  if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(normalizedEmail)) {
    return NextResponse.json({ error: "Enter a valid email address." }, { status: 400 });
  }

  try {
    await db.insert(betaSignups).values({ email: normalizedEmail }).onConflictDoNothing({ target: betaSignups.email });
    return NextResponse.json({ ok: true });
  } catch {
    return NextResponse.json({ error: "We couldn’t save your signup. Please try again." }, { status: 503 });
  }
}
