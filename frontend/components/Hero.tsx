"use client";

import Link from "next/link";

import type { Overview } from "@/lib/types";
import { ArrowUpRight, ChartIcon, RefreshIcon } from "./icons";

const FALLBACK_PROMPTS = [
  "Compare les 10 pays les plus heureux en 2025.",
  "Comment le score de la France a-t-il évolué depuis 2019 ?",
  "Quelles régions affichent le score moyen le plus élevé en 2025 ?",
  "Décompose le score de la Finlande en 2025.",
];

function formatScore(value: number): string {
  return value.toLocaleString("fr-FR", { minimumFractionDigits: 3, maximumFractionDigits: 3 });
}

function formatInt(value: number): string {
  return value.toLocaleString("fr-FR");
}

export default function Hero({
  overview,
  loading,
  error,
  onRetry,
  onPick,
}: {
  overview: Overview | null;
  loading: boolean;
  error: string | null;
  onRetry: () => void;
  onPick: (prompt: string) => void;
}) {
  const prompts = overview?.exemples?.length ? overview.exemples : FALLBACK_PROMPTS;
  const latestYear = overview?.meta.derniere_annee ?? 2025;

  return (
    <div className="heroWrap">
      <div className="heroMeta">
        <p className="heroMetaLabel">
          <span className="heroMetaDot" aria-hidden />
          Observatoire du bonheur mondial
        </p>
        <p className="heroMetaYears">Éditions 2019 — 2025</p>
      </div>

      <div className="heroGrid">
        <div className="heroCopy">
          <h1 className="heroTitle">
            <span className="heroLine">Le bonheur</span>
            <span className="heroLine">mondial,</span>
            <span className="heroLine">en clair.</span>
          </h1>
          <p className="heroLead">
            Posez une question sur sept ans de classements, de scores et d’écarts entre 155 pays.
            L’agent interroge les données, construit le graphique et vous explique ce qu’il montre.
          </p>

          <div className="promptBlock">
            <p className="promptLabel">Commencez par une question</p>
            <ul className="promptList">
              {prompts.map((prompt) => (
                <li key={prompt}>
                  <button type="button" className="promptItem" onClick={() => onPick(prompt)}>
                    <span>{prompt}</span>
                    <ArrowUpRight width={18} height={18} className="promptArrow" />
                  </button>
                </li>
              ))}
            </ul>
          </div>

          <Link href="/explorer" className="heroExploreLink">
            <span className="heroExploreIcon" aria-hidden>
              <ChartIcon width={17} height={17} />
            </span>
            <span className="heroExploreText">
              <strong>Explorer les 10 graphiques</strong>
              <small>Filtrer par période, région et pays</small>
            </span>
            <ArrowUpRight width={17} height={17} className="heroExploreArrow" />
          </Link>
        </div>

        <aside className="podium" aria-label={`Palmarès ${latestYear}`}>
          <div className="podiumSun" aria-hidden />
          <header className="podiumHead">
            <div>
              <p className="podiumEyebrow">Classement {latestYear}</p>
              <h2 className="podiumTitle">
                Les cinq pays
                <br />
                les plus heureux
              </h2>
            </div>
            <span className="podiumScale">Score / 8</span>
          </header>

          {loading && !overview && (
            <div className="podiumSkeleton" aria-hidden>
              {[0, 1, 2, 3, 4].map((index) => (
                <div className="skeletonRow" key={index}>
                  <span className="skeletonLine skeletonShort" />
                  <span className="skeletonLine skeletonBar" />
                </div>
              ))}
            </div>
          )}

          {!loading && error && !overview && (
            <div className="podiumError" role="status">
              <p className="podiumErrorTitle">Le classement n’est pas disponible.</p>
              <p className="podiumErrorText">
                Le service de données ne répond pas. Vérifiez que le backend FastAPI est démarré, puis réessayez.
              </p>
              <button type="button" className="ghostButton" onClick={onRetry}>
                <RefreshIcon width={16} height={16} />
                Réessayer
              </button>
            </div>
          )}

          {overview && (
            <>
              <ol className="podiumList">
                {overview.top_pays.map((country) => (
                  <li className="podiumRow" key={country.iso3}>
                    <span className="podiumRank" aria-label={`Rang ${country.rang}`}>
                      {String(country.rang).padStart(2, "0")}
                    </span>
                    <span className="podiumName">
                      <span className="podiumCountry">{country.pays}</span>
                      <span className="podiumRegion">{country.region}</span>
                    </span>
                    <span className="podiumValue">{formatScore(country.score)}</span>
                    <span className="podiumBar" aria-hidden>
                      <span
                        className="podiumBarFill"
                        style={{ width: `${Math.max(4, Math.min(100, (country.score / 8) * 100))}%` }}
                      />
                    </span>
                  </li>
                ))}
              </ol>
              <p className="podiumFoot">
                {formatInt(overview.meta.nb_pays_derniere_annee)} pays classés en {latestYear} ·{" "}
                {formatInt(overview.meta.nb_lignes)} observations depuis {overview.meta.annees[0]}
              </p>
            </>
          )}
        </aside>
      </div>
    </div>
  );
}
