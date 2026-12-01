"use client";

import React, { use, useEffect, useRef, useState } from "react";
import dynamic from "next/dynamic";
import { AlertCircle, Headphones, MessageSquare, Mic, Send } from "lucide-react";

const WidgetVoiceRoom = dynamic(
  () => import("@/components/WidgetVoiceRoom").then((mod) => mod.WidgetVoiceRoom),
  {
    ssr: false,
    loading: () => (
      <div className="text-[12px] text-gray-500 py-4">Loading voice room...</div>
    ),
  },
);
import { AgentItemCards } from "@/components/AgentItemCards";
import { API_BASE } from "@/lib/api";
import { scrollContainerToBottom } from "@/lib/scroll";
import type { AgentWidgetConfig, ChatCard } from "@/lib/types";

interface PublicConfig {
  agent_name: string;
  greeting_message: string;
  supported_languages: string[];
  config: AgentWidgetConfig;
}

interface PublicChatResponse {
  call_session_id: string;
  reply: string;
  cards: ChatCard[];
  latency_ms: number;
}

interface PublicVoiceSession {
  call_session_id: string;
  room_name: string;
  livekit_url: string;
  participant_token: string;
  agent_name: string;
}

interface WidgetMessage {
  id: string;
  role: "user" | "agent";
  text: string;
  cards?: ChatCard[];
}

export default function PublicEmbedWidgetPage({
  params,
}: {
  params: Promise<{ widgetKey: string }>;
}) {
  const { widgetKey } = use(params);

  const [visitorToken, setVisitorToken] = useState<string | null>(null);
  const [config, setConfig] = useState<PublicConfig | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [tab, setTab] = useState<"chat" | "voice">("chat");
  const [messages, setMessages] = useState<WidgetMessage[]>([]);
  const [chatSessionId, setChatSessionId] = useState<string | null>(null);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);

  // Optional visitor details (captured only if enabled or visitor enters them)
  const [visitorName, setVisitorName] = useState("");
  const [visitorPhone, setVisitorPhone] = useState("");
  const [visitorEmail, setVisitorEmail] = useState("");

  // Live voice WebRTC state
  const [voiceSession, setVoiceSession] = useState<PublicVoiceSession | null>(null);
  const [startingVoice, setStartingVoice] = useState(false);

  const scrollContainerRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (messages.length === 0) return;
    requestAnimationFrame(() => scrollContainerToBottom(scrollContainerRef.current));
  }, [messages.length]);

  useEffect(() => {
    let active = true;
    async function load() {
      try {
        const res = await fetch(`${API_BASE}/public/widget/${encodeURIComponent(widgetKey)}/config`);
        if (!res.ok) {
          const errBody = await res.json().catch(() => ({}));
          throw new Error(errBody.detail || "Unable to load assistant widget.");
        }
        const data: PublicConfig = await res.json();
        const sessionRes = await fetch(`${API_BASE}/public/widget/${encodeURIComponent(widgetKey)}/session`, { method: "POST" });
        if (!sessionRes.ok) throw new Error("Unable to create a visitor session. Please try again.");
        const session: { token: string } = await sessionRes.json();
        if (!active) return;
        setVisitorToken(session.token);
        setConfig(data);
        if (data.config.mode === "voice") setTab("voice");
        if (data.greeting_message) {
          setMessages([{ id: "greeting", role: "agent", text: data.greeting_message }]);
        }
      } catch (err) {
        if (active) setError(err instanceof Error ? err.message : "Failed to initialize widget.");
      } finally {
        if (active) setLoading(false);
      }
    }
    void load();
    return () => {
      active = false;
    };
  }, [widgetKey]);

  useEffect(() => {
    if (!chatSessionId || !visitorToken) return;
    function handleUnload() {
      const url = `${API_BASE}/public/widget/${encodeURIComponent(widgetKey)}/chat/${encodeURIComponent(chatSessionId!)}/end`;
      void fetch(url, {
        method: "POST", keepalive: true,
        headers: { Authorization: `Bearer ${visitorToken}` },
      });
    }
    window.addEventListener("beforeunload", handleUnload);
    return () => window.removeEventListener("beforeunload", handleUnload);
  }, [widgetKey, chatSessionId, visitorToken]);

  function getVisitorPayload() {
    if (!visitorName.trim() && !visitorPhone.trim() && !visitorEmail.trim()) {
      return undefined;
    }
    return {
      name: visitorName.trim() || undefined,
      phone_e164: visitorPhone.trim() || undefined,
      email: visitorEmail.trim() || undefined,
    };
  }

  async function handleSendChat(e: React.FormEvent) {
    e.preventDefault();
    const text = input.trim();
    if (!text || sending || !visitorToken) return;

    setMessages((prev) => [...prev, { id: `${Date.now()}-u`, role: "user", text }]);
    setInput("");
    setError(null);
    setSending(true);
    try {
      const res = await fetch(`${API_BASE}/public/widget/${encodeURIComponent(widgetKey)}/chat`, {
        method: "POST",
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${visitorToken}` },
        body: JSON.stringify({
          message: text,
          call_session_id: chatSessionId,
          visitor: getVisitorPayload(),
        }),
      });
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        throw new Error(body.detail || body.message || "Chat request failed");
      }
      const data: PublicChatResponse = await res.json();
      setChatSessionId(data.call_session_id);
      setMessages((prev) => [
        ...prev,
        { id: `${Date.now()}-a`, role: "agent", text: data.reply, cards: data.cards },
      ]);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Chat turn failed");
    } finally {
      setSending(false);
    }
  }

  async function startVoiceCall() {
    setStartingVoice(true);
    setError(null);
    try {
      const res = await fetch(
        `${API_BASE}/public/widget/${encodeURIComponent(widgetKey)}/voice-session`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json", Authorization: `Bearer ${visitorToken}` },
          body: JSON.stringify({
            participant_name: visitorName.trim() || "Website Visitor",
            visitor: getVisitorPayload(),
            prior_chat_session_id: chatSessionId,
          }),
        },
      );
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        throw new Error(body.detail || body.message || "Could not start live voice session");
      }
      const data: PublicVoiceSession = await res.json();
      setVoiceSession(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Live voice failed to start");
    } finally {
      setStartingVoice(false);
    }
  }

  async function endVoiceCall() {
    if (!voiceSession || !visitorToken) return;
    const callId = voiceSession.call_session_id;
    setVoiceSession(null);
    try {
      const res = await fetch(`${API_BASE}/public/widget/${encodeURIComponent(widgetKey)}/voice/${callId}/end`, {
        method: "POST", headers: { Authorization: `Bearer ${visitorToken}` },
      });
      if (!res.ok) throw new Error("The call disconnected, but the server could not confirm it ended.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to end the call.");
    }
  }

  if (loading) {
    return (
      <div className="flex h-screen items-center justify-center bg-white text-[13px] text-gray-500">
        Connecting assistant...
      </div>
    );
  }

  if (!config) {
    return (
      <div className="flex h-screen flex-col items-center justify-center bg-white p-6 text-center">
        <AlertCircle className="mb-2 h-6 w-6 text-rose-500" />
        <p className="text-[13px] font-medium text-gray-900">Assistant Unavailable</p>
        <p className="mt-1 text-[12px] text-gray-500">{error || "Widget is disabled."}</p>
      </div>
    );
  }

  const accent = config.config.accent_color || "#111827";
  const allowChat = config.config.mode === "both" || config.config.mode === "chat";
  const allowVoice = config.config.mode === "both" || config.config.mode === "voice";

  return (
    <div className="flex h-screen flex-col bg-white text-gray-900">
      <div
        style={{ backgroundColor: accent }}
        className="flex items-center justify-between px-4 py-3 text-white"
      >
        <div className="min-w-0">
          <p className="truncate text-[13.5px] font-semibold">{config.agent_name}</p>
          {config.config.subtitle && (
            <p className="truncate text-[11px] text-white/80">{config.config.subtitle}</p>
          )}
        </div>

        {allowChat && allowVoice && (
          <div className="flex rounded-lg bg-white/15 p-0.5 text-[11px] font-medium">
            <button
              type="button"
              onClick={() => setTab("chat")}
              className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 cursor-pointer transition ${
                tab === "chat" ? "bg-white text-gray-900" : "text-white hover:bg-white/10"
              }`}
            >
              <MessageSquare className="h-3 w-3" />
              Chat
            </button>
            <button
              type="button"
              onClick={() => setTab("voice")}
              className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 cursor-pointer transition ${
                tab === "voice" ? "bg-white text-gray-900" : "text-white hover:bg-white/10"
              }`}
            >
              <Mic className="h-3 w-3" />
              Voice
            </button>
          </div>
        )}
      </div>

      {config.config.collect_visitor_info && (
        <div className="grid grid-cols-3 gap-1.5 border-b border-gray-200 bg-[#fbfbfc] px-3 py-2">
          <input
            type="text"
            value={visitorName}
            onChange={(e) => setVisitorName(e.target.value)}
            placeholder="Your name"
            className="rounded border border-gray-200 bg-white px-2 py-1 text-[11px] focus:outline-none"
          />
          <input
            type="text"
            value={visitorPhone}
            onChange={(e) => setVisitorPhone(e.target.value)}
            placeholder="Phone (+...)"
            className="rounded border border-gray-200 bg-white px-2 py-1 text-[11px] focus:outline-none"
          />
          <input
            type="email"
            value={visitorEmail}
            onChange={(e) => setVisitorEmail(e.target.value)}
            placeholder="Email"
            className="rounded border border-gray-200 bg-white px-2 py-1 text-[11px] focus:outline-none"
          />
        </div>
      )}

      {error && (
        <div className="mx-3 mt-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-[11.5px] text-rose-700">
          {error}
        </div>
      )}

      {tab === "chat" && allowChat ? (
        <>
          <div
            ref={scrollContainerRef}
            className="flex-1 space-y-3 overflow-y-auto overscroll-contain bg-gray-50/40 p-3.5"
          >
            {messages.map((msg) => (
              <div
                key={msg.id}
                className={`flex flex-col ${msg.role === "agent" ? "items-start" : "items-end"}`}
              >
                <div
                  style={msg.role === "user" ? { backgroundColor: accent } : undefined}
                  className={`max-w-[90%] rounded-2xl px-3.5 py-2.5 text-[12.5px] leading-relaxed ${
                    msg.role === "agent"
                      ? "border border-[#e5e7eb] bg-white text-gray-800 rounded-tl-xs"
                      : "text-white rounded-tr-xs"
                  }`}
                >
                  <p className="whitespace-pre-wrap">{msg.text}</p>
                  {msg.cards && msg.cards.length > 0 && (
                    <AgentItemCards cards={msg.cards} accentColor={accent} />
                  )}
                </div>
              </div>
            ))}
          </div>

          <form
            onSubmit={handleSendChat}
            className="flex items-center gap-2 border-t border-gray-200 bg-white p-3"
          >
            <input
              type="text"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder="Ask anything..."
              className="flex-1 rounded-lg border border-gray-200 px-3 py-2 text-[12.5px] focus:border-gray-400 focus:outline-none"
            />
            <button
              type="submit"
              disabled={sending || !input.trim()}
              style={{ backgroundColor: accent }}
              className="inline-flex items-center justify-center rounded-lg px-3 py-2 text-white hover:opacity-90 disabled:opacity-50 cursor-pointer"
            >
              <Send className="h-4 w-4" />
            </button>
          </form>
        </>
      ) : (
        <div className="flex flex-1 flex-col items-center justify-center p-6 text-center">
          {!voiceSession ? (
            <>
              <div className="mb-3 rounded-full border border-gray-200 bg-[#fbfbfc] p-4">
                <Headphones className="h-7 w-7 text-gray-700" />
              </div>
              <p className="text-[13.5px] font-semibold text-gray-900">
                Talk to {config.agent_name}
              </p>
              <p className="mt-1 max-w-xs text-[12px] text-gray-500">
                Click below to start a live real-time voice conversation right in your browser.
              </p>
              <button
                type="button"
                disabled={startingVoice}
                onClick={startVoiceCall}
                style={{ backgroundColor: accent }}
                className="mt-4 inline-flex items-center gap-2 rounded-full px-5 py-2.5 text-[12.5px] font-medium text-white hover:opacity-90 disabled:opacity-50 cursor-pointer"
              >
                <Mic className="h-4 w-4" />
                <span>{startingVoice ? "Connecting..." : "Start Voice Call"}</span>
              </button>
            </>
          ) : (
            <WidgetVoiceRoom
              token={voiceSession.participant_token}
              serverUrl={voiceSession.livekit_url}
              onDisconnected={() => { void endVoiceCall(); }}
            />
          )}
        </div>
      )}
    </div>
  );
}
