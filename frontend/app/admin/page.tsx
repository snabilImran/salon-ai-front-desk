"use client";

// Staff-side admin page for Phase 3 (the Eyes): upload intake-form photos,
// watch the AI read them, and review anything it wasn't sure about.
// AI drafts → human decides. That's FR3.3 in one page.

import { useCallback, useEffect, useRef, useState } from "react";

const API = "http://localhost:8000";

type Extracted = Record<
  string,
  { value: string | boolean | null; confidence: number } | string
>;

type IntakeRecord = {
  id: number;
  file_name: string;
  full_name: string | null;
  phone: string | null;
  email: string | null;
  allergies: string | null;
  preferred_stylist: string | null;
  consent_given: number;
  overall_confidence: number;
  status: "approved" | "needs_review" | "rejected";
  review_reasons: string[];
  extracted_json: Extracted;
  created_at: string;
};

const EDITABLE = ["full_name", "phone", "email", "allergies", "preferred_stylist"] as const;

const STATUS_STYLE: Record<string, string> = {
  approved: "bg-green-100 text-green-800 ring-green-300",
  needs_review: "bg-amber-100 text-amber-800 ring-amber-300",
  rejected: "bg-red-100 text-red-700 ring-red-300",
};

function ConfidenceChip({ value }: { value: number }) {
  const color =
    value >= 0.8 ? "bg-green-50 text-green-700" : "bg-amber-50 text-amber-700";
  return (
    <span className={`ml-2 rounded-full px-1.5 py-0.5 text-[10px] ${color}`}>
      {(value * 100).toFixed(0)}%
    </span>
  );
}

export default function AdminIntake() {
  const [records, setRecords] = useState<IntakeRecord[]>([]);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [edits, setEdits] = useState<Record<number, Record<string, string>>>({});
  const fileRef = useRef<HTMLInputElement>(null);

  const refresh = useCallback(async () => {
    try {
      const res = await fetch(`${API}/api/intake/records`);
      setRecords((await res.json()).records);
    } catch {
      setMessage("Cannot reach the backend on port 8000 — is it running?");
    }
  }, []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  async function upload(file: File) {
    setBusy(true);
    setMessage(`Reading ${file.name} — the AI is looking at the form…`);
    try {
      const form = new FormData();
      form.append("file", file);
      const res = await fetch(`${API}/api/intake/upload`, { method: "POST", body: form });
      const data = await res.json();
      setMessage(
        data.status === "approved"
          ? `✅ ${file.name}: read and auto-approved (confidence ${(data.overall_confidence * 100).toFixed(0)}%)`
          : `🟡 ${file.name}: sent to review — ${data.reasons.join("; ")}`
      );
      await refresh();
    } catch {
      setMessage(`Upload of ${file.name} failed — check the backend logs.`);
    } finally {
      setBusy(false);
      if (fileRef.current) fileRef.current.value = "";
    }
  }

  async function decide(rec: IntakeRecord, action: "approve" | "reject") {
    setBusy(true);
    try {
      await fetch(`${API}/api/intake/${rec.id}/review`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action, corrections: edits[rec.id] ?? {} }),
      });
      setMessage(`Record #${rec.id} ${action === "approve" ? "approved" : "rejected"}.`);
      await refresh();
    } finally {
      setBusy(false);
    }
  }

  function setEdit(id: number, field: string, value: string) {
    setEdits((prev) => ({ ...prev, [id]: { ...(prev[id] ?? {}), [field]: value } }));
  }

  return (
    <div className="min-h-screen bg-gradient-to-br from-rose-50 via-purple-50 to-amber-50 p-6">
      <div className="mx-auto max-w-4xl">
        <header className="mb-6 flex items-center justify-between">
          <div>
            <h1 className="text-2xl font-semibold text-gray-800">
              👀 Intake Forms — Staff Review
            </h1>
            <p className="text-sm text-gray-500">
              Upload a photo/scan/PDF of a new-client form. The AI reads it; you approve it.
            </p>
          </div>
          <a href="/admin/analytics" className="rounded-full bg-white px-4 py-2 text-xs text-purple-700 shadow hover:bg-purple-50">
            📔 Dashboard →
          </a>
          <label className="cursor-pointer rounded-full bg-gradient-to-r from-purple-600 to-rose-500 px-5 py-2.5 text-sm font-medium text-white hover:opacity-90">
            {busy ? "Working…" : "⬆ Upload form"}
            <input
              ref={fileRef}
              type="file"
              accept=".png,.jpg,.jpeg,.pdf"
              className="hidden"
              disabled={busy}
              onChange={(e) => e.target.files?.[0] && upload(e.target.files[0])}
            />
          </label>
        </header>

        {message && (
          <div className="mb-4 rounded-xl bg-white p-3 text-sm text-gray-700 shadow">
            {message}
          </div>
        )}

        <div className="space-y-4">
          {records.length === 0 && (
            <p className="text-center text-sm text-gray-400">
              No intake records yet — upload a form to see the Eyes in action.
            </p>
          )}
          {records.map((rec) => (
            <div key={rec.id} className="rounded-2xl bg-white p-4 shadow">
              <div className="mb-3 flex items-center justify-between">
                <div className="text-sm text-gray-500">
                  #{rec.id} · {rec.file_name} · {rec.created_at}
                </div>
                <span
                  className={`rounded-full px-3 py-1 text-xs font-medium ring-1 ${STATUS_STYLE[rec.status]}`}
                >
                  {rec.status.replace("_", " ")} · min conf{" "}
                  {(rec.overall_confidence * 100).toFixed(0)}%
                </span>
              </div>

              {rec.review_reasons.length > 0 && rec.status === "needs_review" && (
                <ul className="mb-3 rounded-lg bg-amber-50 p-2 text-xs text-amber-800">
                  {rec.review_reasons.map((r, i) => (
                    <li key={i}>⚠ {r}</li>
                  ))}
                </ul>
              )}

              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                {EDITABLE.map((field) => {
                  const ex = rec.extracted_json[field] as {
                    value: string | null;
                    confidence: number;
                  };
                  return (
                    <label key={field} className="text-xs text-gray-500">
                      {field.replace("_", " ")}
                      <ConfidenceChip value={ex?.confidence ?? 0} />
                      <input
                        defaultValue={(rec[field] as string) ?? ""}
                        disabled={rec.status !== "needs_review" || busy}
                        onChange={(e) => setEdit(rec.id, field, e.target.value)}
                        className="mt-1 w-full rounded-lg border border-gray-200 bg-gray-50 px-2 py-1.5 text-sm text-gray-800 disabled:opacity-60"
                      />
                    </label>
                  );
                })}
                <div className="text-xs text-gray-500">
                  consent
                  <div className="mt-1 text-sm">
                    {rec.consent_given ? "✅ given" : "❌ NOT given"}
                  </div>
                </div>
              </div>

              {rec.status === "needs_review" && (
                <div className="mt-3 flex gap-2">
                  <button
                    onClick={() => decide(rec, "approve")}
                    disabled={busy}
                    className="rounded-full bg-green-600 px-4 py-1.5 text-xs font-medium text-white hover:bg-green-700 disabled:opacity-50"
                  >
                    ✓ Approve (with my fixes)
                  </button>
                  <button
                    onClick={() => decide(rec, "reject")}
                    disabled={busy}
                    className="rounded-full bg-red-600 px-4 py-1.5 text-xs font-medium text-white hover:bg-red-700 disabled:opacity-50"
                  >
                    ✗ Reject
                  </button>
                </div>
              )}
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
