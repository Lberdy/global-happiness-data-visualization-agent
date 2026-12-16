"use client";

import Link from "next/link";

import type { Overview } from "@/lib/types";
import { ArrowUpRight, ChartIcon, PlusIcon, SunMark } from "./icons";

function formatInt(value: number): string {
  return value.toLocaleString("fr-FR");
}

export default function Sidebar({
  overview,
  loading,
  error,
  hasConversation,
  onNewChat,
}: {
  overview: Overview | null;
  loading: boolean;
  error: string | null;
  hasConversation: boolean;
  onNewChat: () => void;
}) {
  const meta = overview?.meta;
  const connected = Boolean(overview) && !error;
  const modelReady = overview?.service.model_configured ?? false;

  const statusLabel = loading
    ? "Connexion au service…"
    : !connected
      ? "Service indisponible"
      : modelReady
        ? "Agent prêt"
        : "Modèle à configurer";
  const statusTone = loading ? "pending" : !connected ? "offline" : modelReady ? "ready" : "warning";

  return (
    <aside className="sidebar" aria-label="Présentation et jeu de données">
      <div className="brand">
        <span className="brandMark" aria-hidden>
          <SunMark width={22} height={22} />
        </span>
        <div>
          <p className="brandName">L’Indice</p>
          <p className="brandTag">Le bonheur mondial, en clair.</p>
        </div>
      </div>

      <button
        type="button"
        className="newChatButton"
        onClick={onNewChat}
        disabled={!hasConversation}
        title={hasConversation ? "Démarrer une nouvelle conversation" : "Vous êtes déjà sur une nouvelle conversation"}
      >
        <PlusIcon width={18} height={18} />
        Nouvelle conversation
      </button>

      <Link href="/explorer" className="sideExploreLink">
        <span className="sideExploreIcon" aria-hidden>
          <ChartIcon width={17} height={17} />
        </span>
        <span className="sideExploreText">
          <strong>Explorer les données</strong>
          <small>10 graphiques filtrables</small>
        </span>
        <ArrowUpRight width={15} height={15} className="sideExploreArrow" />
      </Link>

      <section className="sideSection" aria-label="Jeu de données">
        <p className="sideLabel">Jeu de données</p>
        <p className="sideText">
          Rapport mondial sur le bonheur, sept éditions, indicateurs de score et contributions par pays.
        </p>
        <dl className="sideStats">
          <div>
            <dt>Observations</dt>
            <dd>{meta ? formatInt(meta.nb_lignes) : "1 015"}</dd>
          </div>
          <div>
            <dt>Pays</dt>
            <dd>{meta ? formatInt(meta.nb_pays) : "155"}</dd>
          </div>
          <div>
            <dt>Régions</dt>
            <dd>{meta ? formatInt(meta.nb_regions) : "10"}</dd>
          </div>
          <div>
            <dt>Éditions</dt>
            <dd>{meta ? `${meta.annees[0]}–${meta.annees[meta.annees.length - 1]}` : "2019–2025"}</dd>
          </div>
        </dl>
      </section>

      <section className="sideSection sideMethod" aria-label="Méthode">
        <p className="sideLabel">Comment ça marche</p>
        <ol className="methodList">
          <li>L’agent interroge les données avec des requêtes structurées.</li>
          <li>Il écrit le code Plotly, l’exécute dans un bac à sable et le corrige si besoin.</li>
          <li>Il explique le graphique en français, chiffres à l’appui.</li>
        </ol>
      </section>

      <div className="sideFooter">
        <p className={`sideStatus sideStatus-${statusTone}`}>
          <span className="statusDot" aria-hidden />
          {statusLabel}
        </p>
        <p className="sideSource">Données : bonheur mondial 2019–2025</p>
      </div>
    </aside>
  );
}
