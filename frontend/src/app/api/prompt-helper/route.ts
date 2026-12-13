import { NextResponse } from "next/server";
import { buildStructuredBiPrompt } from "@/lib/prompt-helper";

export async function POST(request: Request) {
  let payload: unknown;

  try {
    payload = await request.json();
  } catch {
    return NextResponse.json({ error: "Enter a request to structure." }, { status: 400 });
  }

  if (!payload || typeof payload !== "object" || Array.isArray(payload)) {
    return NextResponse.json({ error: "Enter a request to structure." }, { status: 400 });
  }

  const body = payload as Record<string, unknown>;
  if (typeof body.request !== "string" || !body.request.trim() || body.request.length > 2000) {
    return NextResponse.json({ error: "Request must contain 1–2,000 characters." }, { status: 400 });
  }

  const datasetName = typeof body.datasetName === "string" ? body.datasetName.slice(0, 120) : "";
  return NextResponse.json({
    prompt: buildStructuredBiPrompt(body.request, datasetName),
  });
}
