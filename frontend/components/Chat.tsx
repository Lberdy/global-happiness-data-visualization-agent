"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";

import { getOverview, getSession, streamChat } from "@/lib/api";
import type {
  AgentStep,
  ChatMessage,
  ChartPayload,
  Overview,
  ServerEvent,
  SessionResponse,
} from "@/lib/types";
import Composer from "./Composer";
import Hero from "./Hero";
import MessageList from "./MessageList";
import Sidebar from "./Sidebar";
import { PlusIcon, ChartIcon, SunMark } from "./icons";

const SESSION_KEY = "lindice.session.v1";

function makeId(prefix: string): string {
  return `${prefix}_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 8)}`;
}

function mapSessionMessages(session: SessionResponse): ChatMessage[] {
  return session.messages.map((message) => ({
    id: message.id,
    role: message.role,
    content: message.content,
    chart: message.chart ?? null,
    created_at: message.created_at,
  }));
}

function truncateTitle(text: string): string {
  const clean = text.replace(/\s+/g, " ").trim();
  return clean.length > 88 ? `${clean.slice(0, 88)}…` : clean;
}

export default function Chat() {
  const [overview, setOverview] = useState<Overview | null>(null);
  const [overviewLoading, setOverviewLoading] = useState(true);
  const [overviewError, setOverviewError] = useState<string | null>(null);

  const [booted, setBooted] = useState(false);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [steps, setSteps] = useState<AgentStep[]>([]);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);

  const sendingRef = useRef(false);
  const abortRef = useRef<AbortController | null>(null);
  const pendingChartRef = useRef<ChartPayload | null>(null);
  const sawFinalRef = useRef(false);
  const sawErrorRef = useRef(false);

  const refreshOverview = useCallback(async () => {
    setOverviewLoading(true);
    try {
      const data = await getOverview();
      setOverview(data);
      setOverviewError(null);
    } catch (error) {
      if ((error as Error).name === "AbortError") return;
      setOverviewError((error as Error).message || "Le service de données est indisponible.");
    } finally {
      setOverviewLoading(false);
    }
  }, []);

  // Initial load: dataset overview + last conversation from localStorage.
  useEffect(() => {
    let cancelled = false;
    void refreshOverview();

    const stored = window.localStorage.getItem(SESSION_KEY);
    if (!stored) {
      setBooted(true);
      return;
    }

    (async () => {
      try {
        const session = await getSession(stored);
        if (cancelled) return;
        if (session && session.messages.length > 0) {
          setSessionId(session.id);
          setMessages(mapSessionMessages(session));
        } else {
          window.localStorage.removeItem(SESSION_KEY);
        }
      } catch {
        // Backend unreachable: keep the stored session id so a reload can restore it.
      } finally {
        if (!cancelled) setBooted(true);
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [refreshOverview]);

  useEffect(() => {
    return () => {
      abortRef.current?.abort();
    };
  }, []);

  // Keep the newest content in view while the agent works or after a message lands.
  // Scroll the whole document (not just the end marker) so the sticky composer,
  // which sits after the conversation in the flow, never hides the last lines.
  useEffect(() => {
    const frame = requestAnimationFrame(() => {
      window.scrollTo({ top: document.documentElement.scrollHeight, behavior: "auto" });
    });
    return () => cancelAnimationFrame(frame);
  }, [messages, steps, sending]);

  const scrollToBottom = useCallback(() => {
    const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    window.scrollTo({
      top: document.documentElement.scrollHeight,
      behavior: reduceMotion ? "auto" : "smooth",
    });
  }, []);

  const handleEvent = useCallback((event: ServerEvent) => {
    switch (event.event) {
      case "session": {
        const id = event.data.session_id;
        setSessionId(id);
        window.localStorage.setItem(SESSION_KEY, id);
        break;
      }
      case "status": {
        const incoming = event.data;
        setSteps((previous) => {
          const index = previous.findIndex((step) => step.id === incoming.id);
          if (index === -1) return [...previous, incoming];
          const next = [...previous];
          next[index] = { ...next[index], ...incoming };
          return next;
        });
        break;
      }
      case "chart": {
        pendingChartRef.current = event.data;
        break;
      }
      case "final": {
        sawFinalRef.current = true;
        const pendingChart = pendingChartRef.current;
        const chart =
          event.data.chart_id && pendingChart && pendingChart.id === event.data.chart_id
            ? pendingChart
            : null;
        pendingChartRef.current = null;
        setMessages((previous) => [
          ...previous,
          {
            id: event.data.message_id || makeId("a"),
            role: "assistant",
            content: event.data.content,
            chart,
          },
        ]);
        setSteps([]);
        break;
      }
      case "error": {
        sawErrorRef.current = true;
        setMessages((previous) => [
          ...previous,
          {
            id: makeId("err"),
            role: "assistant",
            content: event.data.message,
            isError: true,
          },
        ]);
        setSteps([]);
        break;
      }
      case "done":
        break;
    }
  }, []);

  const runTurn = useCallback(
    async (rawText: string, existingSessionId: string | null) => {
      const prompt = rawText.trim();
      if (!prompt || sendingRef.current) return;

      sendingRef.current = true;
      setSending(true);
      setInput("");
      setSteps([]);
      pendingChartRef.current = null;
      sawFinalRef.current = false;
      sawErrorRef.current = false;
      setMessages((previous) => [
        ...previous,
        { id: makeId("u"), role: "user", content: prompt },
      ]);

      const controller = new AbortController();
      abortRef.current = controller;

      try {
        await streamChat({
          sessionId: existingSessionId,
          message: prompt,
          signal: controller.signal,
          onEvent: handleEvent,
        });
        if (!sawFinalRef.current && !sawErrorRef.current) {
          setSteps([]);
          setMessages((previous) => [
            ...previous,
            {
              id: makeId("err"),
              role: "assistant",
              isError: true,
              content: "La réponse s’est interrompue avant la fin. Vous pouvez réessayer.",
            },
          ]);
        }
      } catch (error) {
        if ((error as Error).name === "AbortError") return;
        setSteps([]);
        setMessages((previous) => [
          ...previous,
          {
            id: makeId("err"),
            role: "assistant",
            isError: true,
            content: (error as Error).message || "Une erreur est survenue. Réessayez.",
          },
        ]);
      } finally {
        if (abortRef.current === controller) {
          abortRef.current = null;
          sendingRef.current = false;
          setSending(false);
        }
      }
    },
    [handleEvent],
  );

  const handleSubmit = useCallback(() => {
    if (sendingRef.current) return;
    void runTurn(input, sessionId);
  }, [input, runTurn, sessionId]);

  const handlePick = useCallback(
    (prompt: string) => {
      if (sendingRef.current) return;
      void runTurn(prompt, sessionId);
    },
    [runTurn, sessionId],
  );

  const handleRetry = useCallback(() => {
    if (sendingRef.current) return;
    let lastUserIndex = -1;
    for (let index = messages.length - 1; index >= 0; index -= 1) {
      if (messages[index].role === "user") {
        lastUserIndex = index;
        break;
      }
    }
    if (lastUserIndex === -1) return;
    const prompt = messages[lastUserIndex].content;
    setMessages((previous) => previous.slice(0, lastUserIndex));
    void runTurn(prompt, sessionId);
  }, [messages, runTurn, sessionId]);

  const handleNewChat = useCallback(() => {
    abortRef.current?.abort();
    abortRef.current = null;
    sendingRef.current = false;
    setSending(false);
    pendingChartRef.current = null;
    sawFinalRef.current = false;
    sawErrorRef.current = false;
    setSessionId(null);
    setMessages([]);
    setSteps([]);
    setInput("");
    window.localStorage.removeItem(SESSION_KEY);
    if (!overview) void refreshOverview();
    window.scrollTo({ top: 0, behavior: "auto" });
  }, [overview, refreshOverview]);

  const showHero = booted && messages.length === 0 && !sending;
  const hasConversation = messages.length > 0 || sending;
  const firstUserMessage = messages.find((message) => message.role === "user");
  const conversationTitle = firstUserMessage ? truncateTitle(firstUserMessage.content) : "Conversation";

  return (
    <div className="shell">
      <Sidebar
        overview={overview}
        loading={overviewLoading && !overview}
        error={overviewError && !overview ? overviewError : null}
        hasConversation={hasConversation}
        onNewChat={handleNewChat}
      />

      <main className="main">
        <div className="mobileBar">
          <div className="mobileBrand">
            <span className="mobileMark" aria-hidden>
              <SunMark width={17} height={17} />
            </span>
            <span className="mobileBrandName">L’Indice</span>
          </div>
          <div className="mobileActions">
            <Link
              href="/explorer"
              className="mobileIconButton"
              aria-label="Explorer les données"
              title="Explorer les données"
            >
              <ChartIcon width={17} height={17} />
            </Link>
            <button
              type="button"
              className="mobileNewChat"
              onClick={handleNewChat}
              disabled={!hasConversation}
            >
              <PlusIcon width={16} height={16} />
              Nouvelle conversation
            </button>
          </div>
        </div>

        {!booted ? (
          <div className="bootScreen" role="status" aria-live="polite">
            <SunMark width={26} height={26} className="spin" />
            <span>Ouverture de votre espace…</span>
          </div>
        ) : showHero ? (
          <Hero
            overview={overview}
            loading={overviewLoading && !overview}
            error={overviewError && !overview ? overviewError : null}
            onRetry={() => void refreshOverview()}
            onPick={handlePick}
          />
        ) : (
          <div className="chatWrap">
            <header className="chatTop">
              <div className="chatTopText">
                <p className="chatKicker">Conversation</p>
                <h1 className="chatHeading" title={conversationTitle}>
                  {conversationTitle}
                </h1>
              </div>
              <span className="chatYears">2019 — 2025</span>
            </header>

            <MessageList
              messages={messages}
              steps={steps}
              sending={sending}
              onRetry={handleRetry}
              onChartReady={scrollToBottom}
            />
          </div>
        )}

        {booted && (
          <Composer
            value={input}
            onChange={setInput}
            onSubmit={handleSubmit}
            sending={sending}
            sticky={!showHero}
          />
        )}
      </main>
    </div>
  );
}
