"""Explorer payload and filtered re-rendering for the data laboratory.

The explorer page needs the whole cleaned dataset in the browser so its ten charts
can filter and recompute instantly. The payload is deliberately compact: rows are
arrays in a fixed column order, and country names/regions are joined from the
``pays`` table instead of being repeated 1,015 times.

The same module re-runs a stored chart's Plotly code on a filtered copy of its own
dataset. That is the only faithful way to filter an already-rendered figure: Plotly
figures do not carry the underlying rows.
"""

from __future__ import annotations

import logging
import tempfile
from pathlib import Path
from typing import Any, Iterable

import pandas as pd
from pydantic import BaseModel, ConfigDict, Field

from .data import HappinessData
from .executor import ExecutorService

logger = logging.getLogger("lindice.explorer")

# Fixed order of the tuple rows returned by ``/api/explorer/data``.
ROW_COLUMNS: list[str] = [
    "annee",
    "iso3",
    "score",
    "rang",
    "pib",
    "soutien",
    "sante",
    "liberte",
    "generosite",
    "corruption",
    "dystopia",
    "ic_bas",
    "ic_haut",
]

METRIQUES: list[dict[str, str]] = [
    {"id": "score", "label": "Score de bonheur", "courte": "Score", "unite": "/ 8"},
    {"id": "rang", "label": "Rang officiel", "courte": "Rang", "unite": ""},
    {"id": "pib", "label": "PIB par habitant", "courte": "PIB", "unite": "pts"},
    {"id": "soutien", "label": "Soutien social", "courte": "Soutien", "unite": "pts"},
    {"id": "sante", "label": "Espérance de vie en bonne santé", "courte": "Santé", "unite": "pts"},
    {"id": "liberte", "label": "Liberté de faire ses choix", "courte": "Liberté", "unite": "pts"},
    {"id": "generosite", "label": "Générosité", "courte": "Générosité", "unite": "pts"},
    {"id": "corruption", "label": "Perception de la corruption", "courte": "Corruption", "unite": "pts"},
    {"id": "dystopia", "label": "Résidu dystopique", "courte": "Dystopie", "unite": "pts"},
    {"id": "ic_bas", "label": "Borne basse de l’intervalle", "courte": "IC bas", "unite": "/ 8"},
    {"id": "ic_haut", "label": "Borne haute de l’intervalle", "courte": "IC haut", "unite": "/ 8"},
]


class ChartFilterError(Exception):
    """A filter that cannot be applied, reported to the browser in French."""


class ChartFilterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    annees: list[int] | None = Field(default=None, max_length=20)
    regions: list[str] | None = Field(default=None, max_length=20)
    pays: list[str] | None = Field(default=None, max_length=200)


def build_explorer_payload(data: HappinessData) -> dict[str, Any]:
    """Return the compact dataset consumed by the explorer page."""
    frame = data.df
    rows: list[list[Any]] = []
    for row in frame[ROW_COLUMNS].itertuples(index=False, name=None):
        values: list[Any] = []
        for column, value in zip(ROW_COLUMNS, row):
            if column in ("annee", "rang"):
                values.append(int(value))
            elif isinstance(value, float):
                values.append(round(value, 4))
            else:
                values.append(str(value))
        rows.append(values)

    countries = [
        {"iso3": iso, "nom": name, "region": region}
        for iso, name, region in (
            frame[["iso3", "pays", "region"]]
            .drop_duplicates(subset=["iso3"])
            .sort_values("pays")
            .itertuples(index=False, name=None)
        )
    ]

    return {
        "meta": {
            "annees": data.years,
            "regions": data.regions,
            "metriques": METRIQUES,
            "colonnes": ROW_COLUMNS,
            "nb_lignes": int(len(frame)),
            "nb_pays": len(data.countries),
            "derniere_annee": max(data.years),
            "note_corruption": (
                "Pour la corruption, une contribution plus élevée signifie une corruption perçue plus faible."
            ),
            "note_score": (
                "Les six composantes et le résidu dystopique sont des contributions au score, pas des "
                "indicateurs bruts : leur somme vaut le score à 0,003 près."
            ),
        },
        "pays": countries,
        "lignes": rows,
    }


def _resolve_regions(data: HappinessData, values: Iterable[str]) -> list[str]:
    found, unknown, suggestions = data.resolve_regions(values)
    if unknown:
        hint = f" Suggestions : {', '.join(suggestions)}." if suggestions else ""
        raise ChartFilterError(
            f"Région(s) inconnue(s) : {', '.join(unknown)}.{hint} "
            f"Régions disponibles : {', '.join(data.regions)}."
        )
    return found


def _resolve_countries(data: HappinessData, values: Iterable[str]) -> list[str]:
    found, unknown, suggestions = data.resolve_countries(values)
    if unknown:
        hint = f" Vouliez-vous dire : {', '.join(suggestions)} ?" if suggestions else ""
        raise ChartFilterError(
            f"Pays inconnu(s) : {', '.join(unknown)}.{hint} Utilisez les noms français ou le code ISO-3."
        )
    return found


def apply_chart_filters(
    frame: pd.DataFrame,
    *,
    annees: list[int] | None,
    regions: list[str] | None,
    pays: list[str] | None,
    data: HappinessData,
) -> pd.DataFrame:
    """Filter a chart dataset on the dimensions it actually contains."""
    result = frame

    if annees:
        if "annee" not in result.columns:
            raise ChartFilterError(
                "Ce graphique ne contient pas la colonne « annee » : le filtre par année ne peut pas s’appliquer."
            )
        result = result[result["annee"].isin([int(year) for year in annees])]

    if regions:
        if "region" not in result.columns:
            raise ChartFilterError(
                "Ce graphique ne contient pas la colonne « region » : le filtre par région ne peut pas s’appliquer."
            )
        wanted = _resolve_regions(data, regions)
        result = result[result["region"].isin(wanted)]

    if pays:
        isos = _resolve_countries(data, pays)
        if "iso3" in result.columns:
            result = result[result["iso3"].isin(isos)]
        elif "pays" in result.columns:
            names = {data.countries[iso] for iso in isos if iso in data.countries}
            result = result[result["pays"].isin(names)]
        else:
            raise ChartFilterError(
                "Ce graphique ne contient ni « iso3 » ni « pays » : le filtre par pays ne peut pas s’appliquer."
            )

    return result


def render_filtered_chart(
    *,
    chart: dict[str, Any],
    dataset_path: Path,
    payload: ChartFilterRequest,
    data: HappinessData,
    executor: ExecutorService,
) -> dict[str, Any]:
    """Re-run the stored Plotly code on a filtered copy of its dataset."""
    try:
        frame = pd.read_csv(dataset_path, encoding="utf-8-sig")
    except Exception as exc:  # pragma: no cover - filesystem failure
        raise ChartFilterError(f"Le jeu de données du graphique est illisible : {exc}") from exc

    source_rows = int(len(frame))
    filtered = apply_chart_filters(
        frame,
        annees=payload.annees,
        regions=payload.regions,
        pays=payload.pays,
        data=data,
    )
    if filtered.empty:
        raise ChartFilterError(
            "Aucune ligne du jeu de données du graphique ne correspond à ces filtres. "
            "Élargissez la période, la région ou le pays."
        )

    with tempfile.TemporaryDirectory(prefix="lindice-filter-") as tmp:
        filtered_path = Path(tmp) / "filtered.csv"
        filtered.to_csv(filtered_path, index=False, encoding="utf-8-sig")
        result = executor.run(filtered_path, str(chart["code"]))

    if not result.get("ok"):
        # The traceback is for the logs; the person only needs to know what to do.
        logger.warning("chart_filter_failed chart=%s error=%s", chart.get("id"), result.get("error"))
        raise ChartFilterError(
            "Ce graphique ne peut pas être redessiné avec cette sélection : son code attend "
            "probablement davantage de lignes. Élargissez le filtre ou revenez au graphique d’origine."
        )

    return {
        "figure": result["figure"],
        "nb_lignes": int(len(filtered)),
        "nb_lignes_source": source_rows,
        "colonnes": [str(column) for column in filtered.columns],
        "avertissements": result.get("warnings") or [],
        "filtres": payload.model_dump(exclude_none=True),
    }
