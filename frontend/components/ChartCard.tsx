"use client";

import dynamic from "next/dynamic";
import Link from "next/link";
import { useRef, useState } from "react";

import type { ChartPayload, FilteredChart } from "@/lib/types";
import ChartDataExplorer from "./ChartDataExplorer";
import { ArrowUpRight, ChartIcon, ChevronDown } from "./icons";

const PlotlyChart = dynamic(() => import("./PlotlyChart"), {
  ssr: false,
  loading: () => (
    <div className="plotlyWrap">
      <div className="plotlyOverlay">
        <span>Chargement du graphique…</span>
      </div>
    </div>
  ),
});

export default function ChartCard({
  chart,
  onReady,
}: {
  chart: ChartPayload;
  onReady?: () => void;
}) {
  const [exploreOpen, setExploreOpen] = useState(false);
  const [filtered, setFiltered] = useState<FilteredChart | null>(null);
  const readyRef = useRef(false);
  const figure = filtered?.figure ?? chart.figure;

  const handleReady = () => {
    if (readyRef.current) return;
    readyRef.current = true;
    onReady?.();
  };

  return (
    <section className="chartCard" aria-label={chart.title}>
      <header className="chartHeader">
        <p className="chartKicker">
          <span className="kickerDot" aria-hidden />
          Graphique interactif
          {filtered && <span className="chartFilteredTag">Vue filtrée</span>}
        </p>
        <h2 className="chartTitle">{chart.title}</h2>
      </header>
      <div className="chartCanvas">
        <PlotlyChart
          figure={figure}
          title={filtered ? `${chart.title} (filtré)` : chart.title}
          onReady={handleReady}
        />
      </div>
      <p className="chartHint">
        Survolez les points pour lire les valeurs · cliquez-glissez pour zoomer · double-cliquez pour
        réinitialiser · cliquez dans la légende pour filtrer les séries.
      </p>

      <div className="chartExploreBar">
        <button
          type="button"
          className="chartExploreToggle"
          onClick={() => setExploreOpen((open) => !open)}
          aria-expanded={exploreOpen}
          aria-controls={`chart-data-${chart.id}`}
        >
          <ChartIcon width={15} height={15} />
          {exploreOpen ? "Masquer l’explorateur" : "Explorer ces données"}
          <ChevronDown width={15} height={15} className={exploreOpen ? "chevronUp" : undefined} />
        </button>
        {filtered && (
          <span className="dataBadge">
            {filtered.nb_lignes} / {filtered.nb_lignes_source} lignes
          </span>
        )}
        <Link className="textButton chartExploreLink" href="/explorer">
          Laboratoire complet
          <ArrowUpRight width={13} height={13} />
        </Link>
      </div>

      {exploreOpen && (
        <div id={`chart-data-${chart.id}`}>
          <ChartDataExplorer chart={chart} filtered={filtered} onFilteredChange={setFiltered} />
        </div>
      )}
    </section>
  );
}
