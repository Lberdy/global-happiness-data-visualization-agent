"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";

import { getExplorerData } from "@/lib/api";
import {
  buildCharts,
  filterRecords,
  summarize,
  toRecords,
  type ExplorerRecord,
} from "@/lib/explorer";
import type { ExplorerFilters, ExplorerPayload, MetricId } from "@/lib/types";
import ExplorerChart from "./ExplorerChart";
import ExplorerFiltersBar from "./ExplorerFilters";
import { ArrowUpRight, ChartIcon, RefreshIcon, SunMark } from "./icons";

const DEFAULT_FILTERS: ExplorerFilters = {
  anneeDebut: 2019,
  anneeFin: 2025,
  regions: [],
  pays: [],
};

export default function Explorer() {
  const [payload, setPayload] = useState<ExplorerPayload | null>(null);
  const [status, setStatus] = useState<"loading" | "ready" | "error">("loading");
  const [error, setError] = useState<string | null>(null);
  const [retryKey, setRetryKey] = useState(0);
  const [filters, setFilters] = useState<ExplorerFilters>(DEFAULT_FILTERS);
  const [axes, setAxes] = useState<{ x: MetricId; y: MetricId }>({ x: "pib", y: "liberte" });

  useEffect(() => {
    const controller = new AbortController();
    setStatus("loading");
    setError(null);

    getExplorerData(controller.signal)
      .then((data) => {
        if (controller.signal.aborted) return;
        setPayload(data);
        setFilters({
          anneeDebut: data.meta.annees[0],
          anneeFin: data.meta.derniere_annee,
          regions: [],
          pays: [],
        });
        setStatus("ready");
      })
      .catch((caught: Error) => {
        if (caught.name === "AbortError") return;
        setError(caught.message || "Le service de données est indisponible.");
        setStatus("error");
      });

    return () => controller.abort();
  }, [retryKey]);

  const allRecords = useMemo<ExplorerRecord[]>(
    () => (payload ? toRecords(payload) : []),
    [payload],
  );
  const records = useMemo(() => filterRecords(allRecords, filters), [allRecords, filters]);
  const summary = useMemo(() => summarize(records, filters), [records, filters]);
  const charts = useMemo(
    () =>
      payload
        ? buildCharts(records, allRecords, filters, axes, payload.meta)
        : [],
    [records, allRecords, filters, axes, payload],
  );

  const updateFilters = useCallback((patch: Partial<ExplorerFilters>) => {
    setFilters((previous) => ({ ...previous, ...patch }));
  }, []);

  const resetFilters = useCallback(() => {
    if (!payload) return;
    setFilters({
      anneeDebut: payload.meta.annees[0],
      anneeFin: payload.meta.derniere_annee,
      regions: [],
      pays: [],
    });
  }, [payload]);

  const handleAxisChange = useCallback((axis: "x" | "y", value: MetricId) => {
    setAxes((previous) => {
      if (axis === "x" && value === previous.y) return { x: value, y: previous.x };
      if (axis === "y" && value === previous.x) return { x: previous.y, y: value };
      return { ...previous, [axis]: value };
    });
  }, []);

  const meta = payload?.meta;
  const isEmpty = status === "ready" && records.length === 0;

  return (
    <div className="explorerPage">
      <header className="explorerTop">
        <Link href="/" className="explorerBrand" aria-label="L’Indice — revenir à la conversation">
          <span className="explorerBrandMark" aria-hidden>
            <SunMark width={21} height={21} />
          </span>
          <span className="explorerBrandText">
            <span className="explorerBrandName">L’Indice</span>
            <span className="explorerBrandTag">Le bonheur mondial, en clair.</span>
          </span>
        </Link>
        <nav className="explorerNav" aria-label="Navigation principale">
          <Link href="/" className="explorerNavLink">
            Conversation
          </Link>
          <span className="explorerNavLink explorerNavActive" aria-current="page">
            Explorateur
          </span>
        </nav>
      </header>

      <main className="explorerMain">
        <section className="explorerHero" aria-labelledby="explorer-title">
          <div className="explorerHeroCopy">
            <p className="explorerKicker">
              <span className="explorerKickerDot" aria-hidden />
              Laboratoire de données · éditions 2019 — 2025
            </p>
            <h1 className="explorerTitle" id="explorer-title">
              Dix graphiques pour lire
              <br />
              le bonheur mondial.
            </h1>
            <p className="explorerLead">
              Filtrez par période, région ou pays : les dix vues se recalculent ensemble. Chaque carte
              répond à une question différente — classement, trajectoires, disparités, anatomie du score.
            </p>
            <Link href="/" className="explorerCta">
              Poser une question à l’agent
              <ArrowUpRight width={17} height={17} />
            </Link>
          </div>

          <dl className="explorerFacts" aria-label="Chiffres clés du jeu de données">
            <div>
              <dt>Observations</dt>
              <dd>{meta ? meta.nb_lignes.toLocaleString("fr-FR") : "—"}</dd>
            </div>
            <div>
              <dt>Pays</dt>
              <dd>{meta ? meta.nb_pays : "—"}</dd>
            </div>
            <div>
              <dt>Régions</dt>
              <dd>{meta ? meta.regions.length : "—"}</dd>
            </div>
            <div>
              <dt>Éditions</dt>
              <dd>{meta ? `${meta.annees[0]}–${meta.annees[meta.annees.length - 1]}` : "—"}</dd>
            </div>
          </dl>
        </section>

        {status === "loading" && (
          <div className="explorerLoading" role="status" aria-live="polite">
            <div className="explorerLoadingHead">
              <SunMark width={20} height={20} className="spin" />
              <span>Chargement des 1 015 observations…</span>
            </div>
            <div className="explorerLoadingGrid" aria-hidden>
              {[0, 1, 2, 3].map((index) => (
                <div className="explorerLoadingCard" key={index}>
                  <span className="skeletonLine skeletonShort" />
                  <span className="skeletonLine skeletonMedium" />
                  <span className="skeletonLine skeletonBar" />
                </div>
              ))}
            </div>
          </div>
        )}

        {status === "error" && (
          <div className="explorerError" role="alert">
            <p className="explorerErrorTitle">Le laboratoire de données n’a pas pu s’ouvrir.</p>
            <p className="explorerErrorText">
              {error ?? "Le service de données ne répond pas."} Vérifiez que le backend FastAPI est
              démarré, puis réessayez.
            </p>
            <button type="button" className="ghostButton" onClick={() => setRetryKey((key) => key + 1)}>
              <RefreshIcon width={16} height={16} />
              Réessayer
            </button>
          </div>
        )}

        {status === "ready" && payload && meta && (
          <>
            <ExplorerFiltersBar
              meta={meta}
              countries={payload.pays}
              filters={filters}
              summary={summary}
              onChange={updateFilters}
              onReset={resetFilters}
            />

            {isEmpty ? (
              <div className="explorerEmpty">
                <span className="explorerEmptyMark" aria-hidden>
                  <ChartIcon width={26} height={26} />
                </span>
                <p className="explorerEmptyTitle">Aucune observation pour ces filtres.</p>
                <p className="explorerEmptyText">
                  Élargissez la période ou retirez une région ou un pays. Les dix graphiques se
                  recalculent dès qu’une ligne correspond.
                </p>
                <button type="button" className="explorerEmptyButton" onClick={resetFilters}>
                  Réinitialiser les filtres
                </button>
              </div>
            ) : (
              <section className="explorerGrid" aria-label="Graphiques de l’explorateur">
                {charts.map((spec) => (
                  <ExplorerChart key={spec.id} spec={spec} onAxisChange={handleAxisChange} />
                ))}
              </section>
            )}

            <footer className="explorerFoot">
              <p>
                Source : Rapport mondial sur le bonheur, éditions 2019–2025 · {meta.nb_lignes}{" "}
                observations, {meta.nb_pays} pays, {meta.regions.length} régions. {meta.note_score}{" "}
                {meta.note_corruption}
              </p>
              <p>
                Les graphiques sont interactifs : survolez, zoomez, cliquez dans la légende pour
                isoler une série. Corrélation n’est pas causalité.
              </p>
            </footer>
          </>
        )}
      </main>
    </div>
  );
}
