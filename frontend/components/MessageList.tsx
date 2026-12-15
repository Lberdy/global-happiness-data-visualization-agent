"use client";

import { useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

import { apiUrl } from "@/lib/api";
import type { AgentStep, ChatMessage } from "@/lib/types";
import ChartCard from "./ChartCard";
import {
  AlertIcon,
  CheckIcon,
  CodeIcon,
  CrossIcon,
  DownloadIcon,
  RefreshIcon,
  SunMark,
} from "./icons";

function StepIcon({ state }: { state: AgentStep["state"] }) {
  if (state === "done") {
    return (
      <span className="stepIcon stepIconDone" aria-hidden>
        <CheckIcon width={13} height={13} />
      </span>
    );
  }
  if (state === "error") {
    return (
      <span className="stepIcon stepIconError" aria-hidden>
        <CrossIcon width={12} height={12} />
      </span>
    );
  }
  return (
    <span className="stepIcon stepIconRunning" aria-hidden>
      <SunMark width={14} height={14} className="spin" />
    </span>
  );
}

function LiveSteps({ steps }: { steps: AgentStep[] }) {
  return (
    <article className="assistantTurn liveTurn" aria-live="polite" aria-label="Progression de l’agent">
      <div className="answerRow">
        <span className="agentAvatar agentAvatarLive" aria-hidden>
          <SunMark width={17} height={17} className="spin" />
        </span>
        <div className="liveBody">
          <ol className="stepList">
            {steps.map((step) => (
              <li key={step.id} className={`stepItem stepItem-${step.state}`}>
                <StepIcon state={step.state} />
                <span>{step.label}</span>
              </li>
            ))}
          </ol>
        </div>
      </div>
    </article>
  );
}

function AssistantMessage({
  message,
  onChartReady,
  onRetry,
  canRetry,
}: {
  message: ChatMessage;
  onChartReady?: () => void;
  onRetry?: () => void;
  canRetry?: boolean;
}) {
  const [codeOpen, setCodeOpen] = useState(false);
  const chart = message.chart;

  if (message.isError) {
    return (
      <article className="assistantTurn">
        <div className="answerRow">
          <span className="agentAvatar agentAvatarError" aria-hidden>
            <AlertIcon width={17} height={17} />
          </span>
          <div className="errorCard" role="alert">
            <p className="errorTitle">La réponse n’a pas abouti</p>
            <p className="errorText">{message.content}</p>
            {canRetry && onRetry && (
              <button type="button" className="retryButton" onClick={onRetry}>
                <RefreshIcon width={15} height={15} />
                Réessayer
              </button>
            )}
          </div>
        </div>
      </article>
    );
  }

  return (
    <article className="assistantTurn">
      {chart && <ChartCard chart={chart} onReady={onChartReady} />}
      <div className="answerRow">
        <span className="agentAvatar" aria-hidden>
          <SunMark width={16} height={16} />
        </span>
        <div className="answerBody">
          <div className="prose">
            <ReactMarkdown remarkPlugins={[remarkGfm]}>{message.content}</ReactMarkdown>
          </div>
          {chart && (
            <>
              <div className="answerTools">
                <a className="textButton" href={apiUrl(chart.csv_url)} download>
                  <DownloadIcon width={16} height={16} />
                  Télécharger les données
                </a>
                <button
                  type="button"
                  className="textButton"
                  onClick={() => setCodeOpen((open) => !open)}
                  aria-expanded={codeOpen}
                >
                  <CodeIcon width={16} height={16} />
                  {codeOpen ? "Masquer le code" : "Voir le code"}
                </button>
              </div>
              {codeOpen && (
                <pre className="codeBlock" tabIndex={0} aria-label="Code Python du graphique">
                  <code>{chart.code}</code>
                </pre>
              )}
            </>
          )}
        </div>
      </div>
    </article>
  );
}

export default function MessageList({
  messages,
  steps,
  sending,
  onRetry,
  onChartReady,
}: {
  messages: ChatMessage[];
  steps: AgentStep[];
  sending: boolean;
  onRetry: () => void;
  onChartReady: () => void;
}) {
  const lastMessage = messages[messages.length - 1];
  const canRetry = !sending && lastMessage?.isError === true;

  return (
    <div className="messageList">
      {messages.map((message) =>
        message.role === "user" ? (
          <div className="userRow" key={message.id}>
            <div className="userBubble">{message.content}</div>
          </div>
        ) : (
          <AssistantMessage
            key={message.id}
            message={message}
            onChartReady={onChartReady}
            onRetry={onRetry}
            canRetry={canRetry}
          />
        ),
      )}
      {sending && steps.length > 0 && <LiveSteps steps={steps} />}
    </div>
  );
}
