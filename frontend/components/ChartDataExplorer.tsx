"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";

import { apiUrl, filterChart } from "@/lib/api";
import { parseCsv, type CsvTable, type CsvValue } from "@/lib/csv";
import { formatInt, formatNumber } from "@/lib/explorer";
import type { ChartPayload, FilteredChart } from "@/lib/types";
import { ArrowUpRight, CrossIcon, DownloadIcon, RefreshIcon, SunMark } from "./icons";

const COLUMN_LABELS: Record<string, string> = {
  annee: "Année",
  rang: "Rang",
  pays: "Pays",
  iso3: "ISO-3",
  region: "Région",
  score: "Score",
  ic_bas: "IC bas",
  ic_haut: "IC haut",
  pib: "PIB",
  soutien: "Soutien",
  sante: "Santé",
  liberte: "Liberté",
  generosite: "Générosité",
  corruption: "Corruption",
  dystopia: "Dystopie",
};

function columnLabel(column: string): string {
  if (COLUMN_LABELS[column]) return COLUMN_LABELS[column];
  return column.replace(/_/g, " ").replace(/^./, (letter) => letter.toUpperCase());
}

function cellText(value: CsvValue): string {
  if (value === null || value === "") return "—";
  if (typeof value === "number") {
    if (Number.isInteger(value)) return formatInt(value);
    return formatNumber(value, 3);
  }
  return value;
}

function uniqueYears(rows: CsvTable["rows"]): number[] {
  const values = new Set<number>();
  for (const row of rows) {
    const year = Number(row.annee);
    if (Number.isFinite(year)) values.add(year);
  }
  return [...values].sort((a, b) => b - a);
}

function uniqueText(rows: CsvTable["rows"], column: string): string[] {
  const values = new Set<string>();
  for (const row of rows) {
    const value = row[column];
    if (value !== null && value !== "") values.add(String(value));
  }
  return [...values].sort((a, b) => a.localeCompare(b, "fr"));
}

function countryOptions(rows: CsvTable["rows"], column: string): { value: string; label: string }[] {
  const options = new Map<string, string>();
  for (const row of rows) {
    const raw = row[column];
    if (raw === null || raw === "") continue;
    const value = String(raw);
    const label = column === "iso3" && row.pays ? String(row.pays) : value;
    options.set(value, label);
  }
  return [...options.entries()]
    .map(([value, label]) => ({ value, label }))
    .sort((a, b) => a.label.localeCompare(b.label, "fr"));
}

export default function ChartDataExplorer({
  chart,
  filtered,
  onFilteredChange,
}: {
  chart: ChartPayload;
  filtered: FilteredChart | null;
  onFilteredChange: (chart: FilteredChart | null) => void;
}) {
  const [table, setTable] = useState<CsvTable | null>(null);
  const [status, setStatus] = useState<"loading" | "ready" | "error">("loading");
  const [loadError, setLoadError] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);
  const [year, setYear] = useState("");
  const [region, setRegion] = useState("");
  const [country, setCountry] = useState("");
  const [replaying, setReplaying] = useState(false);
  const [replayError, setReplayError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    setStatus("loading");
    setLoadError(null);

    fetch(apiUrl(chart.csv_url), { signal: controller.signal, cache: "no-store" })
      .then((response) => {
        if (!response.ok) throw new Error("Le serveur n’a pas pu renvoyer le jeu de données du graphique.");
        return response.text();
      })
      .then((text) => {
        if (controller.signal.aborted) return;
        setTable(parseCsv(text));
        setStatus("ready");
      })
      .catch((caught: Error) => {
        if (caught.name === "AbortError") return;
        setLoadError(caught.message || "Impossible de charger les données du graphique.");
        setStatus("error");
      });

    return () => controller.abort();
  }, [chart.csv_url, reloadKey]);

  const headers = table?.headers ?? [];
  const hasYear = headers.includes("annee");
  const hasRegion = headers.includes("region");
  const countryColumn = headers.includes("iso3") ? "iso3" : headers.includes("pays") ? "pays" : null;
  const hasScore = headers.includes("score");

  const years = useMemo(() => (table && hasYear ? uniqueYears(table.rows) : []), [table, hasYear]);
  const regions = useMemo(() => (table && hasRegion ? uniqueText(table.rows, "region") : []), [table, hasRegion]);
  const countries = useMemo(
    () => (table && countryColumn ? countryOptions(table.rows, countryColumn) : []),
    [table, countryColumn],
  );

  const rows = useMemo(() => {
    if (!table) return [];
    return table.rows.filter((row) => {
      if (hasYear && year !== "" && Number(row.annee) !== Number(year)) return false;
      if (hasRegion && region !== "" && String(row.region) !== region) return false;
      if (countryColumn && country !== "" && String(row[countryColumn]) !== country) return false;
      return true;
    });
  }, [table, hasYear, year, hasRegion, region, countryColumn, country]);

  const active = year !== "" || region !== "" || country !== "";
  const countriesInView = countryColumn
    ? new Set(rows.map((row) => String(row[countryColumn] ?? ""))).size
    : null;
  const averageScore = hasScore
    ? (() => {
        const values = rows
          .map((row) => row.score)
          .filter((value): value is number => typeof value === "number");
        return values.length ? values.reduce((total, value) => total + value, 0) / values.length : null;
      })()
    : null;

  const resetFilters = () => {
    setYear("");
    setRegion("");
    setCountry("");
    setReplayError(null);
    if (filtered) onFilteredChange(null);
  };

  const changeFilter = (setter: (value: string) => void, value: string) => {
    setter(value);
    setReplayError(null);
    if (filtered) onFilteredChange(null);
  };

  const handleReplay = async () => {
    if (!active || rows.length === 0 || replaying) return;
    setReplaying(true);
    setReplayError(null);
    try {
      const result = await filterChart(chart.id, {
        ...(hasYear && year !== "" ? { annees: [Number(year)] } : {}),
        ...(hasRegion && region !== "" ? { regions: [region] } : {}),
        ...(countryColumn && country !== "" ? { pays: [country] } : {}),
      });
      onFilteredChange(result);
    } catch (caught) {
      setReplayError((caught as Error).message || "Le graphique n’a pas pu être recalculé.");
    } finally {
      setReplaying(false);
    }
  };

  return (
    <div className="dataExplorer">
      <header className="dataExplorerHead">
        <div>
          <p className="dataExplorerTitle">Explorer les données du graphique</p>
          <p className="dataExplorerText">
            Filtrez les lignes qui ont servi au graphique, inspectez-les, puis rejouez le code Plotly
            sur ce sous-ensemble.
          </p>
        </div>
        {filtered && (
          <span className="dataBadge">
            Vue filtrée · {formatInt(filtered.nb_lignes)} / {formatInt(filtered.nb_lignes_source)} lignes
          </span>
        )}
      </header>

      {status === "loading" && (
        <div className="dataLoading" role="status">
          <SunMark width={16} height={16} className="spin" />
          Chargement des données du graphique…
        </div>
      )}

      {status === "error" && (
        <div className="dataLoadError" role="alert">
          <p>{loadError}</p>
          <button type="button" className="dataRetry" onClick={() => setReloadKey((key) => key + 1)}>
            <RefreshIcon width={14} height={14} />
            Réessayer
          </button>
        </div>
      )}

      {status === "ready" && table && (
        <>
          {hasYear || hasRegion || countryColumn ? (
            <div className="dataFilters">
              {hasYear && (
                <label className="dataFilter">
                  <span>Année</span>
                  <select value={year} onChange={(event) => changeFilter(setYear, event.target.value)}>
                    <option value="">Toutes</option>
                    {years.map((value) => (
                      <option key={value} value={value}>
                        {value}
                      </option>
                    ))}
                  </select>
                </label>
              )}
              {hasRegion && (
                <label className="dataFilter">
                  <span>Région</span>
                  <select value={region} onChange={(event) => changeFilter(setRegion, event.target.value)}>
                    <option value="">Toutes</option>
                    {regions.map((value) => (
                      <option key={value} value={value}>
                        {value}
                      </option>
                    ))}
                  </select>
                </label>
              )}
              {countryColumn && (
                <label className="dataFilter">
                  <span>Pays</span>
                  <select value={country} onChange={(event) => changeFilter(setCountry, event.target.value)}>
                    <option value="">Tous</option>
                    {countries.map((option) => (
                      <option key={option.value} value={option.value}>
                        {option.label}
                      </option>
                    ))}
                  </select>
                </label>
              )}
              <button type="button" className="dataFilterReset" onClick={resetFilters} disabled={!active && !filtered}>
                Réinitialiser
              </button>
            </div>
          ) : (
            <p className="dataNote">
              Ce jeu de données est déjà agrégé et ne contient ni année, ni région, ni pays : les lignes
              restent consultables, mais ne peuvent pas être filtrées ici.
            </p>
          )}

          <p className="dataCount">
            <strong>{formatInt(rows.length)}</strong> ligne{rows.length > 1 ? "s" : ""} affichée
            {rows.length > 1 ? "s" : ""} sur {formatInt(table.rows.length)}
            {countriesInView !== null && ` · ${formatInt(countriesInView)} pays`}
            {averageScore !== null && ` · score moyen ${formatNumber(averageScore, 3)} / 8`}
          </p>

          <div className="dataTableWrap">
            <table className="dataTable">
              <caption className="srOnly">Aperçu des données utilisées par le graphique</caption>
              <thead>
                <tr>
                  {headers.map((header) => (
                    <th key={header} scope="col">
                      {columnLabel(header)}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows.slice(0, 12).map((row, index) => (
                  <tr key={index}>
                    {headers.map((header) => (
                      <td key={header}>{header === "annee" ? String(row[header] ?? "—") : cellText(row[header])}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
            {rows.length === 0 && <p className="dataEmpty">Aucune ligne ne correspond à ces filtres.</p>}
            {rows.length > 12 && (
              <p className="dataTableFoot">
                Aperçu des 12 premières lignes · téléchargez le CSV pour voir l’ensemble.
              </p>
            )}
          </div>

          <div className="dataActions">
            <button
              type="button"
              className="dataReplay"
              onClick={handleReplay}
              disabled={!active || rows.length === 0 || replaying}
            >
              {replaying ? <SunMark width={15} height={15} className="spin" /> : null}
              {replaying ? "Recalcul en cours…" : "Rejouer le graphique avec ces filtres"}
            </button>
            {filtered && (
              <button type="button" className="dataRestore" onClick={() => onFilteredChange(null)}>
                <CrossIcon width={13} height={13} />
                Graphique d’origine
              </button>
            )}
            <a className="textButton" href={apiUrl(chart.csv_url)} download>
              <DownloadIcon width={15} height={15} />
              CSV complet
            </a>
            <Link className="textButton dataLabLink" href="/explorer">
              Laboratoire complet
              <ArrowUpRight width={14} height={14} />
            </Link>
          </div>

          {replayError && (
            <p className="dataError" role="alert">
              {replayError}
            </p>
          )}

          <p className="dataNote">
            Le graphique est recalculé par le même moteur Plotly, sur le sous-ensemble filtré. Le code
            d’origine peut toutefois imposer ses propres filtres ou agrégations.
          </p>
        </>
      )}
    </div>
  );
}
