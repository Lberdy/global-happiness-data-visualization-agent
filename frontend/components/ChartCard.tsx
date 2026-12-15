"use client";

import dynamic from "next/dynamic";

import type { ChartPayload } from "@/lib/types";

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
  return (
    <section className="chartCard" aria-label={chart.title}>
      <header className="chartHeader">
        <p className="chartKicker">
          <span className="kickerDot" aria-hidden />
          Graphique interactif
        </p>
        <h2 className="chartTitle">{chart.title}</h2>
      </header>
      <div className="chartCanvas">
        <PlotlyChart figure={chart.figure} title={chart.title} onReady={onReady} />
      </div>
      <p className="chartHint">
        Survolez les points pour lire les valeurs · cliquez-glissez pour zoomer · double-cliquez pour réinitialiser ·
        cliquez dans la légende pour filtrer les séries.
      </p>
    </section>
  );
}
