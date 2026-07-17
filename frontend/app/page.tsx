"use client";

// The chat widget a salon would embed on their website.
// "use client" = this component runs in the visitor's browser (it has
// state and click handlers), not on the server.

import { useEffect, useRef, useState } from "react";

type Source = { source: string; section: string; score: number };
type Message = {
  role: "user" | "assistant";
  text: string;
  sources?: Source[];
};

const SUGGESTIONS = [
  "How much is balayage?",
  "What's your cancellation policy?",
  "Do you take walk-ins?",
  "Do I need a patch test for hair color?",
];

export default function Home() {
  const [messages, setMessages] = useState<Message[]>([
    {
      role: "assistant",
      text: "Hi, welcome to Wakeup Beauty Salon! 💜 I'm Grace — I can help with services, prices, policies and hours, book you an appointment, or read your intake form if you attach a photo (📎). What would you like to know?",
    },
  ]);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  // message index -> "up" | "down" once the visitor has rated that reply
  const [rated, setRated] = useState<Record<number, "up" | "down">>({});
  const [salonPhone, setSalonPhone] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    fetch("http://localhost:8000/api/info")
      .then((r) => r.json())
      .then((d) => d.voice_ready && d.salon_phone && setSalonPhone(d.salon_phone))
      .catch(() => {});
  }, []);

  async function uploadForm(file: File) {
    // The Eyes, embedded in the chat: photo/PDF in -> reading out loud.
    setMessages((prev) => [...prev, { role: "user", text: `📎 ${file.name}` }]);
    setLoading(true);
    try {
      const form = new FormData();
      form.append("file", file);
      const res = await fetch("http://localhost:8000/api/intake/upload", {
        method: "POST",
        body: form,
      });
      if (!res.ok) throw new Error(`${res.status}`);
      const data = await res.json();
      const ex = data.extracted;
      const who = [ex.full_name?.value, ex.phone?.value].filter(Boolean).join(" · ");
      const text =
        data.status === "approved"
          ? `Thanks! I've read your form${who ? ` — ${who}` : ""}. Everything looks good, you're all set! ✅`
          : `Thanks! I've read your form${who ? ` — ${who}` : ""}, and passed it to our team for a quick double-check. We'll confirm shortly! 🕐`;
      setMessages((prev) => [...prev, { role: "assistant", text }]);
    } catch {
      setMessages((prev) => [
        ...prev,
        { role: "assistant", text: "Sorry — I couldn't read that file. A clear photo (JPG/PNG) or PDF of the form works best!" },
      ]);
    } finally {
      setLoading(false);
      if (fileRef.current) fileRef.current.value = "";
    }
  }
  // One random ID per widget load — sent with every message so the backend's
  // tracing (Langfuse) can group this visitor's whole conversation together.
  // crypto.randomUUID only exists on https/localhost — fall back gracefully
  // so the widget never crashes when demoed over plain http (e.g. LAN IP).
  const [sessionId] = useState(() =>
    typeof crypto !== "undefined" && "randomUUID" in crypto
      ? crypto.randomUUID()
      : `s-${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`
  );
  const bottomRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, loading]);

  async function send(text: string) {
    const question = text.trim();
    if (!question || loading) return;
    setInput("");
    setMessages((prev) => [...prev, { role: "user", text: question }]);
    setLoading(true);
    try {
      const res = await fetch("http://localhost:8000/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: question, session_id: sessionId }),
      });
      if (!res.ok) throw new Error(`Server error ${res.status}`);
      const data = await res.json();
      setMessages((prev) => [
        ...prev,
        { role: "assistant", text: data.answer, sources: data.sources },
      ]);
    } catch {
      setMessages((prev) => [
        ...prev,
        {
          role: "assistant",
          text: "Sorry — I couldn't reach the salon's system. Is the backend server running on port 8000?",
        },
      ]);
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="flex min-h-screen flex-1 items-center justify-center bg-gradient-to-br from-rose-50 via-purple-50 to-amber-50 p-4">
      <div className="flex h-[85vh] w-full max-w-lg flex-col overflow-hidden rounded-3xl bg-white shadow-2xl">
        {/* Header */}
        <header className="bg-gradient-to-r from-purple-600 to-rose-500 px-6 py-4 text-white">
          <h1 className="text-lg font-semibold">Wakeup Beauty Salon</h1>
          <p className="text-sm text-purple-100">
            Grace · AI Receptionist · online 24/7
            {salonPhone && (
              <>
                {" · "}
                <a href={`tel:${salonPhone}`} className="underline decoration-purple-300 underline-offset-2 hover:text-white">
                  📞 or call {salonPhone}
                </a>
              </>
            )}
          </p>
        </header>

        {/* Messages */}
        <main className="flex-1 space-y-4 overflow-y-auto px-4 py-5">
          {messages.map((m, i) => (
            <div
              key={i}
              className={m.role === "user" ? "flex justify-end" : "flex justify-start"}
            >
              <div
                className={
                  m.role === "user"
                    ? "max-w-[80%] rounded-2xl rounded-br-sm bg-purple-600 px-4 py-2.5 text-sm text-white"
                    : "max-w-[85%] rounded-2xl rounded-bl-sm bg-gray-100 px-4 py-2.5 text-sm text-gray-800"
                }
              >
                <p className="whitespace-pre-wrap">{m.text}</p>
                {m.role === "assistant" && i > 0 && (
                  <div className="mt-1.5 flex gap-1.5">
                    {(["up", "down"] as const).map((dir) => (
                      <button
                        key={dir}
                        disabled={!!rated[i]}
                        onClick={() => {
                          setRated((p) => ({ ...p, [i]: dir }));
                          fetch("http://localhost:8000/api/feedback", {
                            method: "POST",
                            headers: { "Content-Type": "application/json" },
                            body: JSON.stringify({
                              session_id: sessionId,
                              helpful: dir === "up",
                              comment: m.text.slice(0, 120),
                            }),
                          }).catch(() => {});
                        }}
                        className={`rounded-full px-1.5 text-[11px] transition ${
                          rated[i] === dir
                            ? "bg-purple-100 ring-1 ring-purple-300"
                            : rated[i]
                              ? "opacity-30"
                              : "opacity-40 hover:opacity-100"
                        }`}
                        title={dir === "up" ? "Helpful" : "Not helpful"}
                      >
                        {dir === "up" ? "👍" : "👎"}
                      </button>
                    ))}
                  </div>
                )}
                {m.sources && m.sources.length > 0 && (
                  <div className="mt-2 flex flex-wrap gap-1.5 border-t border-gray-200 pt-2">
                    {m.sources.map((s, j) => (
                      <span
                        key={j}
                        title={`similarity ${s.score}`}
                        className="rounded-full bg-white px-2 py-0.5 text-[11px] text-purple-700 ring-1 ring-purple-200"
                      >
                        📄 {s.source.replace(".md", "")} · {s.section}
                      </span>
                    ))}
                  </div>
                )}
              </div>
            </div>
          ))}
          {loading && (
            <div className="flex justify-start">
              <div className="rounded-2xl rounded-bl-sm bg-gray-100 px-4 py-3">
                <span className="inline-flex gap-1">
                  <span className="h-2 w-2 animate-bounce rounded-full bg-purple-400 [animation-delay:0ms]" />
                  <span className="h-2 w-2 animate-bounce rounded-full bg-purple-400 [animation-delay:150ms]" />
                  <span className="h-2 w-2 animate-bounce rounded-full bg-purple-400 [animation-delay:300ms]" />
                </span>
              </div>
            </div>
          )}
          <div ref={bottomRef} />
        </main>

        {/* Suggested questions */}
        <div className="flex gap-2 overflow-x-auto px-4 pb-2">
          {SUGGESTIONS.map((s) => (
            <button
              key={s}
              onClick={() => send(s)}
              disabled={loading}
              className="whitespace-nowrap rounded-full bg-purple-50 px-3 py-1.5 text-xs text-purple-700 ring-1 ring-purple-200 transition hover:bg-purple-100 disabled:opacity-50"
            >
              {s}
            </button>
          ))}
        </div>

        {/* Input */}
        <form
          className="flex items-center gap-2 border-t border-gray-100 p-3"
          onSubmit={(e) => {
            e.preventDefault();
            send(input);
          }}
        >
          <label
            title="Send a photo or PDF of your intake form — I'll read it"
            className={`cursor-pointer rounded-full px-2 py-2 text-lg transition hover:bg-purple-50 ${loading ? "pointer-events-none opacity-40" : ""}`}
          >
            📎
            <input
              ref={fileRef}
              type="file"
              accept="image/jpeg,image/png,application/pdf"
              className="hidden"
              disabled={loading}
              onChange={(e) => e.target.files?.[0] && uploadForm(e.target.files[0])}
            />
          </label>
          <input
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder="Ask about services, prices, policies…"
            className="flex-1 rounded-full border border-gray-200 bg-gray-50 px-4 py-2.5 text-sm text-gray-800 outline-none focus:border-purple-400"
          />
          <button
            type="submit"
            disabled={loading || !input.trim()}
            className="rounded-full bg-gradient-to-r from-purple-600 to-rose-500 px-5 py-2.5 text-sm font-medium text-white transition hover:opacity-90 disabled:opacity-40"
          >
            Send
          </button>
        </form>
      </div>
    </div>
  );
}
