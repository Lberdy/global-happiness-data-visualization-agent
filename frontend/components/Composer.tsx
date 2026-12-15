"use client";

import { useEffect, useRef } from "react";

import { ArrowUp, SunMark } from "./icons";

export default function Composer({
  value,
  onChange,
  onSubmit,
  sending,
  sticky = true,
}: {
  value: string;
  onChange: (value: string) => void;
  onSubmit: () => void;
  sending: boolean;
  sticky?: boolean;
}) {
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const composingRef = useRef(false);

  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 176)}px`;
  }, [value]);

  const canSend = value.trim().length > 0 && !sending;

  return (
    <div className={`composerDock${sticky ? "" : " composerDockStatic"}`}>
      <form
        className="composerBox"
        onSubmit={(event) => {
          event.preventDefault();
          if (canSend) onSubmit();
        }}
      >
        <label htmlFor="question" className="srOnly">
          Votre question sur le bonheur mondial
        </label>
        <textarea
          id="question"
          ref={textareaRef}
          className="composerInput"
          placeholder="Posez une question sur le bonheur mondial…"
          rows={1}
          value={value}
          onChange={(event) => onChange(event.target.value)}
          onCompositionStart={() => {
            composingRef.current = true;
          }}
          onCompositionEnd={() => {
            composingRef.current = false;
          }}
          onKeyDown={(event) => {
            if (event.key === "Enter" && !event.shiftKey && !composingRef.current && !event.nativeEvent.isComposing) {
              event.preventDefault();
              if (canSend) onSubmit();
            }
          }}
          maxLength={4000}
          enterKeyHint="send"
        />
        <button
          type="submit"
          className="sendButton"
          disabled={!canSend}
          aria-label={sending ? "Réponse en cours" : "Envoyer la question"}
          title={sending ? "Réponse en cours" : "Envoyer"}
        >
          {sending ? (
            <SunMark width={19} height={19} className="spin" />
          ) : (
            <ArrowUp width={20} height={20} />
          )}
        </button>
      </form>
      <p className="composerHint">
        {sending
          ? "L’agent interroge les données et prépare le graphique…"
          : "Entrée pour envoyer · Maj + Entrée pour un retour à la ligne"}
      </p>
    </div>
  );
}
