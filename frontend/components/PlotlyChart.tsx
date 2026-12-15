"use client";

import { useEffect, useRef, useState } from "react";

import type { Figure } from "@/lib/types";
import { SunMark } from "./icons";

type PlotlyApi = {
  react: (
    root: HTMLElement,
    data: unknown[],
    layout?: Record<string, unknown>,
    config?: Record<string, unknown>,
  ) => Promise<unknown>;
  purge: (root: HTMLElement) => void;
  Plots: { resize: (root: HTMLElement) => void };
};

type PlotlyModule = { default?: PlotlyApi } & Partial<PlotlyApi>;

function slugifyTitle(title: string): string {
  const slug = title
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/[^a-zA-Z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 60)
    .toLowerCase();
  return slug || "graphique";
}

export default function PlotlyChart({
  figure,
  title,
  onReady,
}: {
  figure: Figure;
  title: string;
  onReady?: () => void;
}) {
  const hostRef = useRef<HTMLDivElement>(null);
  const onReadyRef = useRef(onReady);
  onReadyRef.current = onReady;
  const [status, setStatus] = useState<"loading" | "ready" | "error">("loading");

  useEffect(() => {
    let cancelled = false;
    let plotly: PlotlyApi | null = null;
    let observer: ResizeObserver | null = null;
    let resizeFrame = 0;
    const host = hostRef.current;
    if (!host) return;

    setStatus("loading");
    const config = {
      responsive: true,
      displaylogo: false,
      // Keep the toolbar compact (PNG export + reset); drag-to-zoom and
      // double-click-to-reset still work without the extra buttons.
      modeBarButtonsToRemove: [
        "zoom2d",
        "pan2d",
        "select2d",
        "lasso2d",
        "zoomIn2d",
        "zoomOut2d",
        "autoScale2d",
        "toggleSpikelines",
        "hoverClosestCartesian",
        "hoverCompareCartesian",
        // Plotly Cloud sharing (named sendDataToCloud before Plotly.js 4).
        "sendDataToCloud",
        "sendChartToCloud",
      ],
      displayModeBar: "hover",
      toImageButtonOptions: {
        format: "png",
        filename: slugifyTitle(title),
        height: 900,
        width: 1400,
        scale: 2,
      },
    };

    (async () => {
      try {
        const mod = (await import("plotly.js-dist-min")) as unknown as PlotlyModule;
        const api = mod.default ?? (mod as unknown as PlotlyApi);
        if (!api || typeof api.react !== "function") throw new Error("Module Plotly invalide");
        if (cancelled) return;
        plotly = api;
        await api.react(
          host,
          figure.data,
          { ...figure.layout, autosize: true, width: undefined },
          config,
        );
        if (cancelled) return;
        setStatus("ready");
        onReadyRef.current?.();

        if (typeof ResizeObserver !== "undefined") {
          observer = new ResizeObserver(() => {
            cancelAnimationFrame(resizeFrame);
            resizeFrame = requestAnimationFrame(() => {
              try {
                api.Plots.resize(host);
              } catch {
                // Plotly may already have been purged during navigation.
              }
            });
          });
          observer.observe(host);
        }
      } catch (error) {
        console.error("Plotly render failed", error);
        if (!cancelled) setStatus("error");
      }
    })();

    return () => {
      cancelled = true;
      cancelAnimationFrame(resizeFrame);
      observer?.disconnect();
      if (plotly) {
        try {
          plotly.purge(host);
        } catch {
          // ignore purge errors on unmount
        }
      }
    };
  }, [figure, title]);

  return (
    <div className="plotlyWrap">
      <div
        ref={hostRef}
        className="plotlyHost"
        role="img"
        aria-label={`Graphique interactif : ${title}`}
      />
      {status === "loading" && (
        <div className="plotlyOverlay" aria-hidden>
          <SunMark className="spin" width={26} height={26} />
          <span>Chargement du graphique…</span>
        </div>
      )}
      {status === "error" && (
        <div className="plotlyOverlay plotlyOverlayError" role="alert">
          <span>Le graphique interactif n&apos;a pas pu être affiché. Rechargez la page pour réessayer.</span>
        </div>
      )}
    </div>
  );
}
