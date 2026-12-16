import type {
  ExplorerFilters,
  ExplorerPayload,
  ExplorerRow,
  Figure,
  MetricId,
} from "./types";

// ---------------------------------------------------------------------------
// Data model
// ---------------------------------------------------------------------------

export type ExplorerRecord = {
  annee: number;
  iso3: string;
  pays: string;
  region: string;
  score: number;
  rang: number;
  pib: number;
  soutien: number;
  sante: number;
  liberte: number;
  generosite: number;
  corruption: number;
  dystopia: number;
  ic_bas: number;
  ic_haut: number;
};

export const COMPOSANTES: MetricId[] = [
  "pib",
  "soutien",
  "sante",
  "liberte",
  "generosite",
  "corruption",
  "dystopia",
];

const SCATTER_METRICS: MetricId[] = ["score", ...COMPOSANTES];

export type ExplorerChartSpec = {
  id: string;
  kicker: string;
  title: string;
  description: string;
  insight: string;
  figure: Figure;
  wide?: boolean;
  axes?: {
    x: MetricId;
    y: MetricId;
    options: { id: MetricId; label: string }[];
  };
};

// ---------------------------------------------------------------------------
// Palette & typography (matches the backend Plotly template)
// ---------------------------------------------------------------------------

const INK = "#12332b";
const INK_SOFT = "#4b655d";
const INK_MUTE = "#758a82";
const LINE = "#e4eae2";
const SANS = "'Instrument Sans', 'Segoe UI', sans-serif";
const TEAL = "#1f6f5c";
const SUN = "#f2b33d";
const CORAL = "#d8673f";
const PAPER = "#fbfcf8";

const PALETTE = [
  "#1F6F5C",
  "#F2B33D",
  "#D8673F",
  "#3E7CB1",
  "#8A6A8F",
  "#79A86B",
  "#C98A5E",
  "#5B8E9D",
  "#B65C6E",
  "#7C8B3F",
];

// ---------------------------------------------------------------------------
// Formatting & small statistics helpers
// ---------------------------------------------------------------------------

export function formatNumber(value: number, digits = 3): string {
  return value.toLocaleString("fr-FR", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}

export function formatInt(value: number): string {
  return value.toLocaleString("fr-FR", { maximumFractionDigits: 0 });
}

function formatSigned(value: number, digits = 2): string {
  return `${value >= 0 ? "+" : "−"}${formatNumber(Math.abs(value), digits)}`;
}

function mean(values: number[]): number {
  return values.reduce((total, value) => total + value, 0) / values.length;
}

function meanOrNull(values: number[]): number | null {
  return values.length ? mean(values) : null;
}

function median(values: number[]): number {
  const sorted = [...values].sort((a, b) => a - b);
  const middle = Math.floor(sorted.length / 2);
  return sorted.length % 2 === 0 ? (sorted[middle - 1] + sorted[middle]) / 2 : sorted[middle];
}

function quantile(values: number[], p: number): number | null {
  if (!values.length) return null;
  const sorted = [...values].sort((a, b) => a - b);
  const position = (sorted.length - 1) * p;
  const low = Math.floor(position);
  const high = Math.ceil(position);
  return sorted[low] + (sorted[high] - sorted[low]) * (position - low);
}

function unique<T>(values: T[]): T[] {
  return Array.from(new Set(values));
}

function pearson(pairs: [number, number][]): number | null {
  if (pairs.length < 3) return null;
  const meanX = mean(pairs.map(([x]) => x));
  const meanY = mean(pairs.map(([, y]) => y));
  let covariance = 0;
  let varianceX = 0;
  let varianceY = 0;
  for (const [x, y] of pairs) {
    covariance += (x - meanX) * (y - meanY);
    varianceX += (x - meanX) ** 2;
    varianceY += (y - meanY) ** 2;
  }
  if (varianceX === 0 || varianceY === 0) return null;
  return covariance / Math.sqrt(varianceX * varianceY);
}

function linearFit(points: { x: number; y: number }[]): { slope: number; intercept: number } | null {
  if (points.length < 3) return null;
  const meanX = mean(points.map((point) => point.x));
  const meanY = mean(points.map((point) => point.y));
  let numerator = 0;
  let denominator = 0;
  for (const point of points) {
    numerator += (point.x - meanX) * (point.y - meanY);
    denominator += (point.x - meanX) ** 2;
  }
  if (denominator === 0) return null;
  const slope = numerator / denominator;
  return { slope, intercept: meanY - slope * meanX };
}

function hexToRgba(hex: string, alpha: number): string {
  const value = hex.replace("#", "");
  const red = parseInt(value.slice(0, 2), 16);
  const green = parseInt(value.slice(2, 4), 16);
  const blue = parseInt(value.slice(4, 6), 16);
  return `rgba(${red}, ${green}, ${blue}, ${alpha})`;
}

// ---------------------------------------------------------------------------
// Filters & summary
// ---------------------------------------------------------------------------

export function filterRecords(records: ExplorerRecord[], filters: ExplorerFilters): ExplorerRecord[] {
  return records.filter((record) => {
    if (record.annee < filters.anneeDebut || record.annee > filters.anneeFin) return false;
    if (filters.regions.length && !filters.regions.includes(record.region)) return false;
    if (filters.pays.length && !filters.pays.includes(record.iso3)) return false;
    return true;
  });
}

export function summarize(records: ExplorerRecord[], filters: ExplorerFilters) {
  const reference = records.filter((record) => record.annee === filters.anneeFin);
  const regionScores = new Map<string, number[]>();
  for (const record of reference) {
    const bucket = regionScores.get(record.region) ?? [];
    bucket.push(record.score);
    regionScores.set(record.region, bucket);
  }
  const regions = [...regionScores.entries()]
    .map(([region, scores]) => ({ region, moyenne: mean(scores) }))
    .sort((a, b) => b.moyenne - a.moyenne);
  return {
    lignes: records.length,
    pays: unique(records.map((record) => record.iso3)).length,
    scoreMoyen: reference.length ? mean(reference.map((record) => record.score)) : null,
    regionTete: regions[0] ?? null,
    regions: regions.length,
  };
}

// ---------------------------------------------------------------------------
// Payload → records
// ---------------------------------------------------------------------------

export function toRecords(payload: ExplorerPayload): ExplorerRecord[] {
  const index = new Map(payload.meta.colonnes.map((column, position) => [column, position]));
  const countryByIso = new Map(payload.pays.map((country) => [country.iso3, country]));
  const cell = (row: ExplorerRow, column: string): number => Number(row[index.get(column) ?? 0]);

  return payload.lignes.map((row) => {
    const iso3 = String(row[index.get("iso3") ?? 1]);
    const country = countryByIso.get(iso3);
    return {
      annee: cell(row, "annee"),
      iso3,
      pays: country?.nom ?? iso3,
      region: country?.region ?? "—",
      score: cell(row, "score"),
      rang: cell(row, "rang"),
      pib: cell(row, "pib"),
      soutien: cell(row, "soutien"),
      sante: cell(row, "sante"),
      liberte: cell(row, "liberte"),
      generosite: cell(row, "generosite"),
      corruption: cell(row, "corruption"),
      dystopia: cell(row, "dystopia"),
      ic_bas: cell(row, "ic_bas"),
      ic_haut: cell(row, "ic_haut"),
    };
  });
}

// ---------------------------------------------------------------------------
// Plotly layout helpers
// ---------------------------------------------------------------------------

function axis(title: string, extra: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    title: { text: title, font: { size: 12, color: INK_SOFT }, standoff: 8 },
    gridcolor: LINE,
    linecolor: "#c7d5cb",
    zeroline: false,
    automargin: true,
    tickfont: { size: 11, color: INK_SOFT },
    ...extra,
  };
}

function baseLayout(overrides: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    font: { family: SANS, size: 12, color: INK_SOFT },
    paper_bgcolor: "rgba(0,0,0,0)",
    plot_bgcolor: "rgba(0,0,0,0)",
    margin: { l: 56, r: 20, t: 10, b: 44 },
    height: 360,
    showlegend: false,
    hoverlabel: {
      bgcolor: INK,
      bordercolor: INK,
      font: { color: "#f7f8f3", family: SANS, size: 12 },
    },
    ...overrides,
  };
}

const LEGEND: Record<string, unknown> = {
  orientation: "h",
  yanchor: "bottom",
  y: 1.02,
  xanchor: "left",
  x: 0,
  font: { size: 10.5, color: INK_SOFT },
  bgcolor: "rgba(0,0,0,0)",
};

function emptyFigure(message: string): Figure {
  return {
    data: [],
    layout: baseLayout({
      height: 300,
      xaxis: { visible: false },
      yaxis: { visible: false },
      annotations: [
        {
          text: message,
          showarrow: false,
          x: 0.5,
          y: 0.5,
          xref: "paper",
          yref: "paper",
          font: { size: 13, color: INK_MUTE },
        },
      ],
    }),
  };
}

function emptySpec(
  id: string,
  kicker: string,
  title: string,
  description: string,
  message: string,
  wide?: boolean,
): ExplorerChartSpec {
  return { id, kicker, title, description, insight: message, figure: emptyFigure(message), wide };
}

function regionColor(region: string, regions: string[]): string {
  const index = regions.indexOf(region);
  return PALETTE[(index >= 0 ? index : 0) % PALETTE.length];
}

function metricLabel(meta: ExplorerPayload["meta"], id: MetricId): string {
  return meta.metriques.find((metric) => metric.id === id)?.label ?? id;
}

function metricShort(meta: ExplorerPayload["meta"], id: MetricId): string {
  return meta.metriques.find((metric) => metric.id === id)?.courte ?? id;
}

function metricAxis(meta: ExplorerPayload["meta"], id: MetricId): string {
  const metric = meta.metriques.find((entry) => entry.id === id);
  if (!metric) return id;
  return metric.unite ? `${metric.label} (${metric.unite})` : metric.label;
}

function yearRange(start: number, end: number): number[] {
  const years: number[] = [];
  for (let year = start; year <= end; year += 1) years.push(year);
  return years;
}

// ---------------------------------------------------------------------------
// Chart — ranking
// ---------------------------------------------------------------------------

function rankingChart(records: ExplorerRecord[], filters: ExplorerFilters): ExplorerChartSpec {
  const year = filters.anneeFin;
  const rows = records
    .filter((record) => record.annee === year)
    .sort((a, b) => a.rang - b.rang)
    .slice(0, 12);
  const title =
    filters.pays.length || filters.regions.length
      ? `Classement de la sélection — ${year}`
      : `Classement mondial — ${year}`;

  if (!rows.length) {
    return emptySpec(
      "classement",
      "01 · Palmarès",
      title,
      "Les douze meilleurs scores de l’année de référence.",
      "Aucun pays ne correspond à ces filtres pour cette année.",
    );
  }

  const ordered = [...rows].reverse();
  const scores = ordered.map((record) => record.score);
  const highest = Math.max(...scores);
  const first = rows[0];
  const second = rows[1];
  const insight = second
    ? `${first.pays} mène avec ${formatNumber(first.score, 3)} points, devant ${second.pays} (${formatNumber(
        second.score,
        3,
      )}), soit ${formatNumber(Math.abs(first.score - second.score), 3)} point d’écart.`
    : `${first.pays} : ${formatNumber(first.score, 3)} points sur 8.`;

  return {
    id: "classement",
    kicker: "01 · Palmarès",
    title,
    description: "Les douze meilleurs scores de l’année de référence, classés par rang officiel.",
    insight,
    figure: {
      data: [
        {
          type: "bar",
          orientation: "h",
          x: scores,
          y: ordered.map((record) => record.pays),
          customdata: ordered.map((record) => [record.rang, record.region]),
          marker: {
            color: ordered.map((record) =>
              record.rang === 1 ? SUN : record.rang <= 3 ? "#e0a33a" : TEAL,
            ),
            line: { width: 0 },
          },
          text: ordered.map((record) => formatNumber(record.score, 3)),
          textposition: "outside",
          textfont: { size: 11, color: INK },
          cliponaxis: false,
          hovertemplate:
            "%{y}<br>Score : %{x:.3f} / 8<br>Rang : %{customdata[0]}<br>%{customdata[1]}<extra></extra>",
        },
      ],
      layout: baseLayout({
        height: 390,
        margin: { l: 118, r: 48, t: 8, b: 40 },
        bargap: 0.32,
        xaxis: axis("Score (/ 8)", {
          range: [0, highest + 0.8],
        }),
        yaxis: axis("", { tickfont: { size: 11, color: INK }, automargin: true }),
      }),
    },
  };
}

// ---------------------------------------------------------------------------
// Chart — evolution
// ---------------------------------------------------------------------------

function evolutionChart(records: ExplorerRecord[], world: ExplorerRecord[], filters: ExplorerFilters): ExplorerChartSpec {
  const years = yearRange(filters.anneeDebut, filters.anneeFin);
  const selected = filters.regions.length > 0 || filters.pays.length > 0;
  const worldMeans = years.map((year) => meanOrNull(world.filter((r) => r.annee === year).map((r) => r.score)));
  const selectionMeans = years.map((year) =>
    meanOrNull(records.filter((r) => r.annee === year).map((r) => r.score)),
  );

  const validWorld = worldMeans.filter((value): value is number => value !== null);
  if (!validWorld.length) {
    return emptySpec(
      "evolution",
      "03 · Trajectoire",
      "Évolution du score moyen",
      "Score moyen par année, comparé à la moyenne mondiale.",
      "Pas assez de données sur cette période.",
      true,
    );
  }

  const traces: Record<string, unknown>[] = [];
  if (!selected) {
    const quartiles = (p: number) =>
      years.map((year) => quantile(world.filter((r) => r.annee === year).map((r) => r.score), p));
    const lowest = quartiles(0.25);
    const highest = quartiles(0.75);
    traces.push({
      type: "scatter",
      mode: "lines",
      x: years,
      y: highest,
      line: { width: 0 },
      hoverinfo: "skip",
      showlegend: false,
    });
    traces.push({
      type: "scatter",
      mode: "lines",
      x: years,
      y: lowest,
      line: { width: 0 },
      fill: "tonexty",
      fillcolor: "rgba(31, 111, 92, 0.11)",
      hoverinfo: "skip",
      showlegend: false,
    });
  }

  traces.push({
    type: "scatter",
    mode: "lines+markers",
    x: years,
    y: worldMeans,
    name: "Moyenne mondiale",
    line: { color: INK_SOFT, width: 2, dash: "dot" },
    marker: { size: 5, color: INK_SOFT },
    hovertemplate: "%{x} : %{y:.3f} / 8<extra>Moyenne mondiale</extra>",
  });

  if (selected) {
    traces.push({
      type: "scatter",
      mode: "lines+markers+text",
      x: years,
      y: selectionMeans,
      name: "Sélection",
      line: { color: TEAL, width: 2.6 },
      marker: { size: 6, color: TEAL },
      text: selectionMeans.map((value) => (value === null ? "" : formatNumber(value, 2))),
      textposition: "top center",
      textfont: { size: 9, color: TEAL },
      hovertemplate: "%{x} : %{y:.3f} / 8<extra>Sélection</extra>",
    });
  }

  const selectionValid = selectionMeans.filter((value): value is number => value !== null);
  const firstSelection = selectionValid[0];
  const lastSelection = selectionValid[selectionValid.length - 1];
  const worldFirst = validWorld[0];
  const worldLast = validWorld[validWorld.length - 1];
  const insight =
    selected && selectionValid.length > 1
      ? `La sélection passe de ${formatNumber(firstSelection, 2)} à ${formatNumber(
          lastSelection,
          2,
        )} points (${formatSigned(lastSelection - firstSelection, 2)}) ; la moyenne mondiale évolue de ${formatSigned(
          worldLast - worldFirst,
          2,
        )}.`
      : validWorld.length === 1
        ? `En ${years[0]}, la moyenne mondiale est de ${formatNumber(worldFirst, 2)} points sur 8.`
        : `La moyenne mondiale passe de ${formatNumber(worldFirst, 2)} à ${formatNumber(
          worldLast,
          2,
        )} points, soit ${formatSigned(worldLast - worldFirst, 2)} sur la période.`;

  const bandValues = traces
    .slice(0, selected ? 0 : 2)
    .flatMap((trace) => trace.y as (number | null)[]);
  const allValues = [
    ...bandValues.filter((value): value is number => value !== null),
    ...worldMeans.filter((value): value is number => value !== null),
    ...selectionMeans.filter((value): value is number => value !== null),
  ];
  const minValue = Math.min(...allValues);
  const maxValue = Math.max(...allValues);

  return {
    id: "evolution",
    kicker: "03 · Trajectoire",
    title: "Évolution du score moyen",
    description: selected
      ? "Score moyen de la sélection par année, comparé à la moyenne mondiale en pointillés."
      : "Score moyen mondial par année ; la bande couvre la moitié centrale des pays (du 1er au 3e quartile).",
    insight,
    wide: true,
    figure: {
      data: traces,
      layout: baseLayout({
        height: 380,
        margin: { l: 56, r: 24, t: 38, b: 42 },
        showlegend: true,
        legend: { ...LEGEND, y: 1.08 },
        xaxis: axis("Année", {
          tickmode: "array",
          tickvals: years,
          ticktext: years.map(String),
          range: [years[0] - 0.25, years[years.length - 1] + 0.25],
        }),
        yaxis: axis("Score moyen (/ 8)", {
          range: [Math.max(0, minValue - 0.35), maxValue + 0.35],
        }),
      }),
    },
  };
}

// ---------------------------------------------------------------------------
// Chart — distribution by region
// ---------------------------------------------------------------------------

function distributionChart(
  records: ExplorerRecord[],
  filters: ExplorerFilters,
  meta: ExplorerPayload["meta"],
): ExplorerChartSpec {
  const year = filters.anneeFin;
  const rows = records.filter((record) => record.annee === year);
  if (!rows.length) {
    return emptySpec(
      "distribution",
      "02 · Disparités",
      `Distribution des scores — ${year}`,
      "Distribution des scores par région pour l’année de référence.",
      "Aucune donnée pour ces filtres.",
    );
  }

  const buckets = new Map<string, number[]>();
  for (const record of rows) {
    const bucket = buckets.get(record.region) ?? [];
    bucket.push(record.score);
    buckets.set(record.region, bucket);
  }
  const groups = [...buckets.entries()]
    .map(([region, scores]) => ({ region, scores, median: median(scores) }))
    .sort((a, b) => b.median - a.median);

  const traces = groups.map((group) => {
    const color = regionColor(group.region, meta.regions);
    return {
      type: "box",
      name: group.region,
      y: group.scores,
      boxpoints: "all",
      jitter: 0.35,
      pointpos: 0,
      marker: { size: 3, color, opacity: 0.55 },
      line: { color, width: 1.4 },
      fillcolor: hexToRgba(color, 0.1),
      hovertemplate: `${group.region}<br>%{y:.3f} / 8<extra></extra>`,
    };
  });

  const first = groups[0];
  const last = groups[groups.length - 1];
  const insight =
    rows.length === 1
      ? `${rows[0].pays} : ${formatNumber(rows[0].score, 2)} points sur 8.`
      : groups.length > 1
      ? `La médiane la plus élevée est en ${first.region} (${formatNumber(
          first.median,
          2,
        )}) ; la plus basse en ${last.region} (${formatNumber(last.median, 2)}).`
      : `En ${first.region}, les scores s’étendent de ${formatNumber(
          Math.min(...first.scores),
          2,
        )} à ${formatNumber(Math.max(...first.scores), 2)} (médiane ${formatNumber(first.median, 2)}).`;

  return {
    id: "distribution",
    kicker: "02 · Disparités",
    title: `Distribution des scores — ${year}`,
    description: "Chaque point est un pays ; la boîte résume le quartile bas, la médiane et le quartile haut.",
    insight,
    figure: {
      data: traces,
      layout: baseLayout({
        height: 420,
        margin: { l: 52, r: 16, t: 10, b: 104 },
        boxmode: "overlay",
        showlegend: false,
        xaxis: axis("Région", { tickangle: -22, tickfont: { size: 10.5, color: INK_SOFT } }),
        yaxis: axis("Score (/ 8)", {
          range: [
            Math.min(...rows.map((record) => record.score)) - 0.25,
            Math.max(...rows.map((record) => record.score)) + 0.25,
          ],
        }),
      }),
    },
  };
}

// ---------------------------------------------------------------------------
// Chart — GDP contribution vs score
// ---------------------------------------------------------------------------

function gdpScoreChart(
  records: ExplorerRecord[],
  filters: ExplorerFilters,
  meta: ExplorerPayload["meta"],
): ExplorerChartSpec {
  const rows = records.filter((record) => record.annee === filters.anneeFin);
  if (rows.length < 2) {
    return emptySpec(
      "pib-score",
      "04 · Moteur économique",
      `PIB et score — ${filters.anneeFin}`,
      "Relation entre la contribution du PIB et le score de bonheur.",
      "Pas assez de pays pour tracer une relation.",
    );
  }

  const soutienValues = rows.map((record) => record.soutien);
  const minSoutien = Math.min(...soutienValues);
  const maxSoutien = Math.max(...soutienValues);
  const sizeFor = (value: number) =>
    maxSoutien === minSoutien ? 8 : 6 + (9 * (value - minSoutien)) / (maxSoutien - minSoutien);

  const buckets = new Map<string, ExplorerRecord[]>();
  for (const record of rows) {
    const bucket = buckets.get(record.region) ?? [];
    bucket.push(record);
    buckets.set(record.region, bucket);
  }

  const traces: Record<string, unknown>[] = [...buckets.entries()]
    .sort(([a], [b]) => a.localeCompare(b, "fr"))
    .map(([region, items]) => ({
      type: "scatter",
      mode: "markers",
      name: region,
      x: items.map((record) => record.pib),
      y: items.map((record) => record.score),
      customdata: items.map((record) => [record.pays, record.soutien]),
      marker: {
        size: items.map((record) => sizeFor(record.soutien)),
        color: regionColor(region, meta.regions),
        opacity: 0.82,
        line: { width: 0.8, color: "rgba(251, 252, 248, 0.9)" },
      },
      hovertemplate:
        "<b>%{customdata[0]}</b><br>PIB : %{x:.3f} pts<br>Score : %{y:.3f} / 8<br>Soutien : %{customdata[1]:.3f} pts<extra></extra>",
    }));

  const fit = linearFit(rows.map((record) => ({ x: record.pib, y: record.score })));
  if (fit) {
    const xs = rows.map((record) => record.pib);
    const minX = Math.min(...xs);
    const maxX = Math.max(...xs);
    traces.push({
      type: "scatter",
      mode: "lines",
      name: "Tendance",
      x: [minX, maxX],
      y: [fit.intercept + fit.slope * minX, fit.intercept + fit.slope * maxX],
      line: { color: INK, width: 1.6, dash: "dash" },
      hoverinfo: "skip",
      showlegend: false,
    });
  }

  const correlation = pearson(rows.map((record) => [record.pib, record.score]));
  const insight =
    correlation === null
      ? "Les contributions du PIB varient trop peu pour estimer une relation fiable."
      : `Corrélation de ${formatNumber(correlation, 2).replace("-", "−")} entre contribution du PIB et score : ${
          Math.abs(correlation) < 0.2
            ? "aucune tendance linéaire nette sur cette sélection."
            : correlation > 0
              ? "les pays où le PIB pèse le plus ont tendance à obtenir un score plus élevé, sans que cela prouve une causalité."
              : "les pays où le PIB pèse le plus ont tendance à obtenir un score plus bas, sans que cela prouve une causalité."
        }`;
  const allX = rows.map((record) => record.pib);
  const allY = rows.map((record) => record.score);

  return {
    id: "pib-score",
    kicker: "04 · Moteur économique",
    title: `PIB et score — ${filters.anneeFin}`,
    description: "Chaque pays de l’année de référence ; la taille du point reflète la contribution du soutien social.",
    insight,
    figure: {
      data: traces,
      layout: baseLayout({
        height: 420,
        margin: { l: 58, r: 18, t: 54, b: 48 },
        showlegend: true,
        legend: { ...LEGEND, y: 1.14 },
        xaxis: axis("Contribution du PIB (points)", {
          range: [Math.min(...allX) - 0.08, Math.max(...allX) + 0.08],
        }),
        yaxis: axis("Score (/ 8)", { range: [Math.min(...allY) - 0.3, Math.max(...allY) + 0.3] }),
      }),
    },
  };
}

// ---------------------------------------------------------------------------
// Chart — component profile by region
// ---------------------------------------------------------------------------

function componentHeatmap(
  records: ExplorerRecord[],
  filters: ExplorerFilters,
  meta: ExplorerPayload["meta"],
): ExplorerChartSpec {
  const rows = records.filter((record) => record.annee === filters.anneeFin);
  if (!rows.length) {
    return emptySpec(
      "composantes-regions",
      "06 · Anatomie du score",
      `Profil des régions — ${filters.anneeFin}`,
      "Contribution moyenne de chaque composante au score, par région.",
      "Aucune donnée pour ces filtres.",
      true,
    );
  }

  const buckets = new Map<string, ExplorerRecord[]>();
  for (const record of rows) {
    const bucket = buckets.get(record.region) ?? [];
    bucket.push(record);
    buckets.set(record.region, bucket);
  }
  const groups = [...buckets.entries()]
    .map(([region, items]) => ({
      region,
      scoreMoyen: mean(items.map((record) => record.score)),
      values: COMPOSANTES.map((component) => mean(items.map((record) => record[component]))),
    }))
    .sort((a, b) => b.scoreMoyen - a.scoreMoyen);

  const z = groups.map((group) => group.values);
  const zMax = Math.max(...z.flat(), 0.1);
  const labels = COMPOSANTES.map((component) => metricShort(meta, component));
  const annotations = z.flatMap((values, rowIndex) =>
    values.map((value, columnIndex) => ({
      x: labels[columnIndex],
      y: groups[rowIndex].region,
      text: formatNumber(value, 2),
      showarrow: false,
      font: { size: 10, color: value > zMax * 0.62 ? PAPER : INK },
      xref: "x",
      yref: "y",
    })),
  );

  const overall = COMPOSANTES.map((component) => ({
    id: component,
    moyenne: mean(rows.map((record) => record[component])),
  })).sort((a, b) => b.moyenne - a.moyenne);
  const best = overall[0];
  const second = overall[1];
  const worst = overall[overall.length - 1];
  const insight = `En ${filters.anneeFin}, ${metricShort(meta, best.id)} (${formatNumber(
    best.moyenne,
    2,
  )} pt en moyenne) et ${metricShort(meta, second.id)} (${formatNumber(
    second.moyenne,
    2,
  )}) pèsent le plus ; ${metricShort(meta, worst.id)} contribue le moins (${formatNumber(
    worst.moyenne,
    2,
  )}).`;

  return {
    id: "composantes-regions",
    kicker: "06 · Anatomie du score",
    title: `Profil des régions — ${filters.anneeFin}`,
    description:
      "Contribution moyenne de chaque composante au score, par région. Ce sont des points, pas des indicateurs bruts.",
    insight,
    wide: true,
    figure: {
      data: [
        {
          type: "heatmap",
          z,
          x: labels,
          y: groups.map((group) => group.region),
          zmin: 0,
          zmax: zMax,
          colorscale: [
            [0, "#f9e2d8"],
            [0.45, "#fbe7b5"],
            [1, "#1f6f5c"],
          ],
          xgap: 2,
          ygap: 2,
          hovertemplate: "%{y}<br>%{x} : %{z:.3f} pt<extra></extra>",
          colorbar: {
            title: { text: "Points", side: "right", font: { size: 11 } },
            thickness: 10,
            len: 0.82,
            tickfont: { size: 10 },
          },
        },
      ],
      layout: baseLayout({
        height: 430,
        margin: { l: 154, r: 26, t: 10, b: 72 },
        annotations,
        xaxis: axis("", { tickangle: -18, tickfont: { size: 11, color: INK } }),
        yaxis: axis("", { tickfont: { size: 11, color: INK } }),
      }),
    },
  };
}

// ---------------------------------------------------------------------------
// Chart — correlation matrix
// ---------------------------------------------------------------------------

function correlationChart(
  records: ExplorerRecord[],
  filters: ExplorerFilters,
  meta: ExplorerPayload["meta"],
): ExplorerChartSpec {
  if (records.length < 10) {
    return emptySpec(
      "correlations",
      "07 · Corrélations",
      "Ce qui va avec le score",
      "Corrélations de Pearson entre le score et ses composantes.",
      "Pas assez de lignes pour calculer des corrélations fiables.",
    );
  }

  const variables: MetricId[] = ["score", ...COMPOSANTES];
  const matrix = variables.map((left) =>
    variables.map((right) => pearson(records.map((record) => [record[left], record[right]])) ?? 0),
  );
  const labels = variables.map((id) => metricShort(meta, id));
  const annotations = matrix.flatMap((values, rowIndex) =>
    values.map((value, columnIndex) => ({
      x: labels[columnIndex],
      y: labels[rowIndex],
      text: formatNumber(value, 2).replace("-", "−"),
      showarrow: false,
      font: { size: 10, color: Math.abs(value) > 0.55 ? PAPER : INK },
      xref: "x",
      yref: "y",
    })),
  );

  let strongest = { id: variables[0], value: 0 };
  for (let index = 1; index < variables.length; index += 1) {
    if (Math.abs(matrix[0][index]) > Math.abs(strongest.value)) {
      strongest = { id: variables[index], value: matrix[0][index] };
    }
  }
  const insight = `La variable la plus corrélée au score est ${metricShort(
    meta,
    strongest.id,
  )} (r = ${formatNumber(strongest.value, 2).replace("-", "−")}). Une corrélation n’implique pas une causalité.`;

  return {
    id: "correlations",
    kicker: "07 · Corrélations",
    title: "Ce qui va avec le score",
    description: `Corrélations de Pearson sur les lignes filtrées (${formatInt(
      records.length,
    )} observations, ${filters.anneeDebut}–${filters.anneeFin}).`,
    insight,
    figure: {
      data: [
        {
          type: "heatmap",
          z: matrix,
          x: labels,
          y: labels,
          zmin: -1,
          zmax: 1,
          colorscale: [
            [0, CORAL],
            [0.5, "#fbfcf8"],
            [1, TEAL],
          ],
          xgap: 2,
          ygap: 2,
          hovertemplate: "%{y} × %{x}<br>r = %{z:.3f}<extra></extra>",
          colorbar: {
            title: { text: "r", side: "right", font: { size: 11 } },
            thickness: 10,
            len: 0.82,
            tickfont: { size: 10 },
          },
        },
      ],
      layout: baseLayout({
        height: 430,
        margin: { l: 86, r: 26, t: 10, b: 78 },
        annotations,
        xaxis: axis("", { tickangle: -28, tickfont: { size: 10.5, color: INK } }),
        yaxis: axis("", { tickfont: { size: 10.5, color: INK } }),
      }),
    },
  };
}

// ---------------------------------------------------------------------------
// Chart — gap to the world average
// ---------------------------------------------------------------------------

function gapChart(
  records: ExplorerRecord[],
  world: ExplorerRecord[],
  filters: ExplorerFilters,
  meta: ExplorerPayload["meta"],
): ExplorerChartSpec {
  const year = filters.anneeFin;
  const rows = records.filter((record) => record.annee === year);
  const worldRows = world.filter((record) => record.annee === year);
  if (!rows.length || !worldRows.length) {
    return emptySpec(
      "ecart-moyenne",
      "08 · Écarts",
      `Écart à la moyenne mondiale — ${year}`,
      "Écart entre le score moyen de chaque région et la moyenne mondiale.",
      "Aucune donnée pour ces filtres.",
    );
  }
  const worldMean = mean(worldRows.map((record) => record.score));
  const buckets = new Map<string, number[]>();
  for (const record of rows) {
    const bucket = buckets.get(record.region) ?? [];
    bucket.push(record.score);
    buckets.set(record.region, bucket);
  }
  const groups = [...buckets.entries()]
    .map(([region, scores]) => ({ region, gap: mean(scores) - worldMean }))
    .sort((a, b) => b.gap - a.gap);
  const maxAbs = Math.max(...groups.map((group) => Math.abs(group.gap)), 0.1);
  const first = groups[0];
  const last = groups[groups.length - 1];
  const position = (gap: number) =>
    `${formatNumber(Math.abs(gap), 2)} point ${gap >= 0 ? "au-dessus" : "en dessous"}`;
  const insight =
    groups.length > 1
      ? `${first.region} est à ${position(first.gap)} de la moyenne mondiale ; ${last.region} est à ${position(last.gap)}.`
      : `${first.region} est à ${position(first.gap)} de la moyenne mondiale.`;

  return {
    id: "ecart-moyenne",
    kicker: "08 · Écarts",
    title: `Écart à la moyenne mondiale — ${year}`,
    description:
      "Score moyen de chaque région moins la moyenne mondiale de l’année. La moyenne mondiale porte sur tous les pays.",
    insight,
    figure: {
      data: [
        {
          type: "bar",
          orientation: "h",
          x: groups.map((group) => group.gap),
          y: groups.map((group) => group.region),
          marker: {
            color: groups.map((group) =>
              group.gap >= 0 ? regionColor(group.region, meta.regions) : hexToRgba(CORAL, 0.85),
            ),
            line: { width: 0 },
          },
          text: groups.map((group) => formatSigned(group.gap, 2)),
          textposition: "outside",
          textfont: { size: 10.5, color: INK },
          cliponaxis: false,
          hovertemplate: "%{y}<br>Écart : %{x:+.3f} point<extra></extra>",
        },
      ],
      layout: baseLayout({
        height: 390,
        margin: { l: 174, r: 48, t: 8, b: 42 },
        bargap: 0.34,
        xaxis: axis("Écart à la moyenne mondiale (points)", {
          range: [-maxAbs * 1.45, maxAbs * 1.45],
          zeroline: true,
          zerolinecolor: "#9fb3a7",
          zerolinewidth: 1,
        }),
        yaxis: axis("", { tickfont: { size: 11, color: INK }, automargin: true }),
      }),
    },
  };
}

// ---------------------------------------------------------------------------
// Chart — trajectories
// ---------------------------------------------------------------------------

function trajectoriesChart(records: ExplorerRecord[], filters: ExplorerFilters): ExplorerChartSpec {
  const year = filters.anneeFin;
  const reference = new Map(
    records.filter((record) => record.annee === year).map((record) => [record.iso3, record]),
  );
  const candidates = filters.pays.length
    ? unique(filters.pays)
    : records
        .filter((record) => record.annee === year)
        .sort((a, b) => a.rang - b.rang)
        .slice(0, 5)
        .map((record) => record.iso3);

  const countries = candidates
    .slice()
    .sort((a, b) => (reference.get(b)?.score ?? -1) - (reference.get(a)?.score ?? -1))
    .map((iso3) => ({
      iso3,
      series: records
        .filter((record) => record.iso3 === iso3)
        .sort((a, b) => a.annee - b.annee),
    }))
    .filter((country) => country.series.length > 0);
  const hidden = Math.max(0, countries.length - 8);
  countries.splice(8);

  const title = filters.pays.length ? "Trajectoires de la sélection" : `Trajectoires du top 5 — ${year}`;
  if (!countries.length) {
    return emptySpec(
      "trajectoires",
      "09 · Trajectoires",
      title,
      "Évolution du score de chaque pays sélectionné.",
      "Aucun pays sélectionné n’a de données sur cette période.",
    );
  }

  const traces = countries.map((country, index) => {
    const color = PALETTE[index % PALETTE.length];
    // A null score on a missing year leaves a visible gap in the line.
    const years = yearRange(country.series[0].annee, country.series[country.series.length - 1].annee);
    const byYear = new Map(country.series.map((record) => [record.annee, record.score]));
    return {
      type: "scatter",
      mode: "lines+markers",
      name: country.series[0].pays,
      x: years,
      y: years.map((value) => byYear.get(value) ?? null),
      connectgaps: false,
      line: { color, width: 2 },
      marker: { size: 5, color },
      hovertemplate: `<b>${country.series[0].pays}</b><br>%{x} : %{y:.3f} / 8<extra></extra>`,
    };
  });

  const changes = countries
    .map((country) => {
      const first = country.series[0];
      const last = country.series[country.series.length - 1];
      return {
        name: first.pays,
        delta: last.score - first.score,
        from: first.annee,
        to: last.annee,
      };
    })
    .sort((a, b) => b.delta - a.delta);
  const best = changes[0];
  const worst = changes[changes.length - 1];
  const change = (entry: (typeof changes)[number]) =>
    `${entry.name} : ${formatSigned(entry.delta, 2)} point (${entry.from}–${entry.to})`;
  const singleYear = changes.every((entry) => entry.from === entry.to);
  const insight = singleYear
    ? "Sélectionnez au moins deux années pour mesurer une évolution."
    : (changes.length > 1
      ? `Plus forte évolution, ${change(best)} ; plus faible, ${change(worst)}.`
      : `${change(best)}.`) +
    (hidden > 0 ? ` Seuls 8 pays de la sélection sont tracés (${hidden} non affiché${hidden > 1 ? "s" : ""}).` : "");

  return {
    id: "trajectoires",
    kicker: "09 · Trajectoires",
    title,
    description:
      "Chaque ligne suit un pays sur la période. Les années manquantes ne sont pas comblées : Eswatini n’a pas de ligne en 2022.",
    insight,
    wide: true,
    figure: {
      data: traces,
      layout: baseLayout({
        height: 420,
        margin: { l: 52, r: 18, t: 56, b: 44 },
        showlegend: true,
        legend: { ...LEGEND, y: 1.12 },
        xaxis: axis("Année", {
          tickmode: "array",
          tickvals: yearRange(filters.anneeDebut, filters.anneeFin),
          ticktext: yearRange(filters.anneeDebut, filters.anneeFin).map(String),
        }),
        yaxis: axis("Score (/ 8)"),
      }),
    },
  };
}

// ---------------------------------------------------------------------------
// Chart — component scatter with axis controls
// ---------------------------------------------------------------------------

function componentScatter(
  records: ExplorerRecord[],
  filters: ExplorerFilters,
  meta: ExplorerPayload["meta"],
  axes: { x: MetricId; y: MetricId },
): ExplorerChartSpec {
  const rows = records.filter((record) => record.annee === filters.anneeFin);
  if (rows.length < 2) {
    return emptySpec(
      "nuage-composantes",
      "05 · À deux variables",
      "Deux composantes, un score",
      "Relation entre deux contributions au score pour l’année de référence.",
      "Pas assez de pays pour tracer ce nuage.",
    );
  }

  const xValues = rows.map((record) => record[axes.x]);
  const yValues = rows.map((record) => record[axes.y]);
  const scores = rows.map((record) => record.score);
  const correlation = pearson(rows.map((record) => [record[axes.x], record[axes.y]]));
  const fit = linearFit(rows.map((record) => ({ x: record[axes.x], y: record[axes.y] })));

  const traces: Record<string, unknown>[] = [
    {
      type: "scatter",
      mode: "markers",
      x: xValues,
      y: yValues,
      customdata: rows.map((record) => [record.pays, record.score]),
      marker: {
        size: 8,
        color: scores,
        cmin: Math.min(...scores),
        cmax: Math.max(...scores),
        colorscale: [
          [0, "#fbe7b5"],
          [0.55, SUN],
          [1, TEAL],
        ],
        showscale: true,
        colorbar: {
          title: { text: "Score", side: "right", font: { size: 11 } },
          thickness: 10,
          len: 0.78,
          tickfont: { size: 10 },
        },
        line: { width: 0.6, color: "rgba(251, 252, 248, 0.85)" },
      },
      hovertemplate:
        "<b>%{customdata[0]}</b><br>X : %{x:.3f}<br>Y : %{y:.3f}<br>Score : %{customdata[1]:.3f} / 8<extra></extra>",
    },
  ];
  if (fit) {
    const minX = Math.min(...xValues);
    const maxX = Math.max(...xValues);
    traces.push({
      type: "scatter",
      mode: "lines",
      x: [minX, maxX],
      y: [fit.intercept + fit.slope * minX, fit.intercept + fit.slope * maxX],
      line: { color: INK, width: 1.5, dash: "dash" },
      hoverinfo: "skip",
      showlegend: false,
    });
  }

  const xLabel = metricShort(meta, axes.x);
  const yLabel = metricShort(meta, axes.y);
  const insight =
    correlation === null
      ? `Impossible d’estimer une corrélation fiable entre ${xLabel} et ${yLabel}.`
      : `Corrélation de ${formatNumber(correlation, 2).replace("-", "−")} entre ${xLabel} et ${yLabel}. La couleur indique le score de bonheur.`;

  return {
    id: "nuage-composantes",
    kicker: "05 · À deux variables",
    title: "Deux composantes, un score",
    description:
      "Chaque pays de l’année de référence. Choisissez deux contributions pour comparer leur relation ; la couleur indique le score.",
    insight,
    axes: {
      x: axes.x,
      y: axes.y,
      options: SCATTER_METRICS.map((id) => ({ id, label: metricShort(meta, id) })),
    },
    figure: {
      data: traces,
      layout: baseLayout({
        height: 420,
        margin: { l: 60, r: 20, t: 12, b: 50 },
        xaxis: axis(metricAxis(meta, axes.x), { range: [Math.min(...xValues) - 0.08, Math.max(...xValues) + 0.08] }),
        yaxis: axis(metricAxis(meta, axes.y), { range: [Math.min(...yValues) - 0.08, Math.max(...yValues) + 0.08] }),
      }),
    },
  };
}

// ---------------------------------------------------------------------------
// Chart — confidence intervals
// ---------------------------------------------------------------------------

function confidenceChart(records: ExplorerRecord[], filters: ExplorerFilters): ExplorerChartSpec {
  const year = filters.anneeFin;
  const rows = records
    .filter((record) => record.annee === year)
    .sort((a, b) => a.rang - b.rang)
    .slice(0, 15);
  if (!rows.length) {
    return emptySpec(
      "intervalles",
      "10 · Incertitude",
      `Intervalles de confiance — ${year}`,
      "Scores et intervalles de confiance des quinze premiers pays.",
      "Aucune donnée pour ces filtres.",
      true,
    );
  }

  const ordered = [...rows].reverse();
  const scores = ordered.map((record) => record.score);
  const highs = ordered.map((record) => record.ic_haut - record.score);
  const lows = ordered.map((record) => record.score - record.ic_bas);
  const widths = rows.map((record) => record.ic_haut - record.ic_bas);
  const widest = rows[widths.indexOf(Math.max(...widths))];
  const narrowest = rows[widths.indexOf(Math.min(...widths))];
  const insight =
    rows.length === 1
      ? `${widest.pays} : score entre ${formatNumber(widest.ic_bas, 2)} et ${formatNumber(widest.ic_haut, 2)}.`
      : `Parmi ces ${rows.length} pays, ${narrowest.pays} affiche l’intervalle le plus étroit (±${formatNumber(
    (narrowest.ic_haut - narrowest.ic_bas) / 2,
    2,
  )}) et ${widest.pays} le plus large (±${formatNumber((widest.ic_haut - widest.ic_bas) / 2, 2)}).`;

  return {
    id: "intervalles",
    kicker: "10 · Incertitude",
    title: `Intervalles de confiance — ${year}`,
    description:
      "Score et intervalle de confiance à 95 % des quinze premiers pays. Plus la barre est longue, plus le classement est incertain.",
    insight,
    wide: true,
    figure: {
      data: [
        {
          type: "scatter",
          mode: "markers",
          x: scores,
          y: ordered.map((record) => record.pays),
          customdata: ordered.map((record) => [record.rang, record.ic_bas, record.ic_haut]),
          marker: { size: 8, color: TEAL, line: { width: 0.8, color: PAPER } },
          error_x: {
            type: "data",
            symmetric: false,
            array: highs,
            arrayminus: lows,
            color: INK_SOFT,
            thickness: 1.2,
            width: 3,
          },
          hovertemplate:
            "%{y}<br>Score : %{x:.3f} / 8<br>IC : %{customdata[1]:.3f} – %{customdata[2]:.3f}<br>Rang : %{customdata[0]}<extra></extra>",
        },
      ],
      layout: baseLayout({
        height: 430,
        margin: { l: 124, r: 34, t: 8, b: 48 },
        xaxis: axis("Score et intervalle de confiance (/ 8)", {
          range: [Math.min(...rows.map((record) => record.ic_bas)) - 0.1, Math.max(...rows.map((record) => record.ic_haut)) + 0.1],
        }),
        yaxis: axis("", { tickfont: { size: 11, color: INK }, automargin: true }),
        showlegend: false,
      }),
    },
  };
}

// ---------------------------------------------------------------------------
// Public builder
// ---------------------------------------------------------------------------

export function buildCharts(
  records: ExplorerRecord[],
  world: ExplorerRecord[],
  filters: ExplorerFilters,
  axes: { x: MetricId; y: MetricId },
  meta: ExplorerPayload["meta"],
): ExplorerChartSpec[] {
  return [
    rankingChart(records, filters),
    distributionChart(records, filters, meta),
    evolutionChart(records, world, filters),
    gdpScoreChart(records, filters, meta),
    componentScatter(records, filters, meta, axes),
    componentHeatmap(records, filters, meta),
    correlationChart(records, filters, meta),
    gapChart(records, world, filters, meta),
    trajectoriesChart(records, filters),
    confidenceChart(records, filters),
  ];
}
