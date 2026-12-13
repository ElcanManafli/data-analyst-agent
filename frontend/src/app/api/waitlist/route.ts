import { NextResponse } from "next/server";
import { getDb } from "@/lib/db";
import { betaSignups } from "@/lib/db/schema";

export async function POST(request: Request) {
  let payload: unknown;

  try {
    payload = await request.json();
  } catch {
    return NextResponse.json({ error: "Enter a valid email address." }, { status: 400 });
  }

  if (!payload || typeof payload !== "object" || Array.isArray(payload)) {
    return NextResponse.json({ error: "Enter a valid email address." }, { status: 400 });
  }

  const body = payload as Record<string, unknown>;
  if (typeof body.website === "string" && body.website.trim()) {
    return NextResponse.json({ ok: true });
  }

  if (typeof body.email !== "string") {
    return NextResponse.json({ error: "Enter a valid email address." }, { status: 400 });
  }

  const email = body.email.trim().toLowerCase();
  if (email.length > 254 || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
    return NextResponse.json({ error: "Enter a valid email address." }, { status: 400 });
  }

  const db = getDb();
  if (!db) {
    return NextResponse.json({ ok: true, demo: true });
  }

  try {
    await db.insert(betaSignups).values({ email });
    return NextResponse.json({ ok: true });
  } catch (error) {
    console.error("[rowvault] Waitlist signup failed", error);
    return NextResponse.json({ error: "We couldn’t save your signup. Please try again." }, { status: 500 });
  }
}
