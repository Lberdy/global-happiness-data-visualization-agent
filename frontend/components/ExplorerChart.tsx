"use client";

import { useEffect, useRef, useState } from "react";

import type { ExplorerChartSpec } from "@/lib/explorer";
import type { MetricId } from "@/lib/types";
import PlotlyChart from "./PlotlyChart";
import { SunMark } from "./icons";

export default function ExplorerChart({
  spec,
  onAxisChange,
}: {
  spec: ExplorerChartSpec;
  onAxisChange: (axis: "x" | "y", value: MetricId) => void;
}) {
  const hostRef = useRef<HTMLDivElement>(null);
  const [visible, setVisible] = useState(false);

  useEffect(() => {
    const host = hostRef.current;
    if (!host || visible) return;
    if (typeof IntersectionObserver === "undefined") {
      setVisible(true);
      return;
    }
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting)) {
          setVisible(true);
          observer.disconnect();
        }
      },
      { rootMargin: "400px 0px" },
    );
    observer.observe(host);
    return () => observer.disconnect();
  }, [visible]);

  return (
    <article className={`explorerCard${spec.wide ? " explorerCardWide" : ""}`} id={spec.id}>
      <header className="explorerCardHead">
        <p className="explorerCardKicker">{spec.kicker}</p>
        <h3 className="explorerCardTitle">{spec.title}</h3>
        <p className="explorerCardDesc">{spec.description}</p>

        {spec.axes && (
          <div className="explorerAxes">
            <label className="explorerAxisField">
              <span>Abscisse</span>
              <select
                value={spec.axes.x}
                onChange={(event) => onAxisChange("x", event.target.value as MetricId)}
              >
                {spec.axes.options.map((option) => (
                  <option key={option.id} value={option.id}>
                    {option.label}
                  </option>
                ))}
              </select>
            </label>
            <label className="explorerAxisField">
              <span>Ordonnée</span>
              <select
                value={spec.axes.y}
                onChange={(event) => onAxisChange("y", event.target.value as MetricId)}
              >
                {spec.axes.options.map((option) => (
                  <option key={option.id} value={option.id}>
                    {option.label}
                  </option>
                ))}
              </select>
            </label>
          </div>
        )}
      </header>

      <div className="explorerChartBox" ref={hostRef}>
        {visible ? (
          <PlotlyChart figure={spec.figure} title={spec.title} />
        ) : (
          <div className="explorerSkeleton" aria-hidden>
            <span className="explorerSkeletonBars">
              <span />
              <span />
              <span />
              <span />
              <span />
            </span>
            <span className="explorerSkeletonLabel">
              <SunMark width={15} height={15} className="spin" />
              Graphique prêt à s’afficher
            </span>
          </div>
        )}
      </div>

      <p className="explorerInsight">
        <span className="insightMark">Lecture</span>
        {spec.insight}
      </p>
    </article>
  );
}
