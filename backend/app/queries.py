from __future__ import annotations

import math
import uuid
from pathlib import Path
from typing import Any, Literal

import pandas as pd
from pydantic import BaseModel, ConfigDict, Field

from .data import (
    COLONNES,
    COLONNES_GROUPEMENT,
    COLONNES_NUMERIQUES,
    HappinessData,
)

AGREGATIONS: dict[str, str] = {
    "moyenne": "mean",
    "somme": "sum",
    "minimum": "min",
    "maximum": "max",
    "mediane": "median",
    "nombre": "count",
}


class Metrique(BaseModel):
    model_config = ConfigDict(extra="forbid")

    colonne: str
    agregat: Literal["moyenne", "somme", "minimum", "maximum", "mediane", "nombre"]


class GetDataArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    colonnes: list[str] | None = Field(default=None)
    filtres_annees: list[int] | None = Field(default=None)
    filtres_pays: list[str] | None = Field(default=None)
    filtres_regions: list[str] | None = Field(default=None)
    groupe_par: list[str] | None = Field(default=None)
    metriques: list[Metrique] | None = Field(default=None)
    tri_colonne: str | None = Field(default=None)
    tri_ordre: Literal["asc", "desc"] = "asc"
    limite: int = Field(default=300, ge=1, le=2000)


class QueryError(Exception):
    """A query problem that should be reported to the agent so it can correct itself."""


def _json_scalar(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        return None
    if hasattr(value, "item"):
        value = value.item()
    if isinstance(value, float):
        return round(value, 4)
    return value


def _json_records(frame: pd.DataFrame) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for row in frame.to_dict(orient="records"):
        records.append({str(key): _json_scalar(value) for key, value in row.items()})
    return records


def _dataframe_stats(frame: pd.DataFrame) -> dict[str, dict[str, Any]]:
    stats: dict[str, dict[str, Any]] = {}
    if frame.empty:
        return stats
    for col in frame.columns:
        if pd.api.types.is_numeric_dtype(frame[col]):
            series = frame[col].dropna()
            if series.empty:
                continue
            stats[str(col)] = {
                "min": round(float(series.min()), 4),
                "max": round(float(series.max()), 4),
                "moyenne": round(float(series.mean()), 4),
                "mediane": round(float(series.median()), 4),
            }
    return stats


class QueryService:
    """Turns structured tool arguments into a materialized dataset artifact."""

    def __init__(self, data: HappinessData, datasets_dir: Path):
        self.data = data
        self.datasets_dir = datasets_dir
        self.datasets_dir.mkdir(parents=True, exist_ok=True)
        self._df = data.df

    # ------------------------------------------------------------------ helpers
    def dataset_path(self, dataset_id: str) -> Path:
        if not dataset_id.startswith("ds_") or not all(c in "0123456789abcdef" for c in dataset_id[3:]):
            raise QueryError("Identifiant de jeu de données invalide.")
        path = self.datasets_dir / f"{dataset_id}.csv"
        if not path.exists():
            raise QueryError(
                "Ce jeu de données n'existe plus. Appelez get_data à nouveau pour en créer un."
            )
        return path

    def _apply_filters(self, args: GetDataArgs) -> tuple[pd.DataFrame, list[str]]:
        frame = self._df
        notes: list[str] = []

        if args.filtres_annees:
            years = list(dict.fromkeys(int(y) for y in args.filtres_annees))
            unknown_years = [y for y in years if y not in self.data.years]
            if unknown_years:
                raise QueryError(
                    f"Année(s) inconnue(s) : {unknown_years}. Années disponibles : {self.data.years}."
                )
            frame = frame[frame["annee"].isin(years)]

        if args.filtres_regions:
            regions, unknown, suggestions = self.data.resolve_regions(args.filtres_regions)
            if unknown:
                hint = f" Suggestions : {', '.join(suggestions)}." if suggestions else ""
                raise QueryError(
                    f"Région(s) inconnue(s) : {unknown}.{hint} Régions disponibles : {', '.join(self.data.regions)}."
                )
            frame = frame[frame["region"].isin(regions)]

        if args.filtres_pays:
            isos, unknown, suggestions = self.data.resolve_countries(args.filtres_pays)
            if unknown:
                hint = f" Vouliez-vous dire : {', '.join(suggestions)} ?" if suggestions else ""
                raise QueryError(
                    f"Pays inconnu(s) : {unknown}.{hint} Utilisez les noms français, les noms d'origine ou le code ISO-3."
                )
            frame = frame[frame["iso3"].isin(isos)]
            noted = [
                f"{name} (données absentes pour certaines années)"
                for iso, name in self.data.countries.items()
                if iso in isos and not set(self.data.years).issubset(set(frame[frame["iso3"] == iso]["annee"]))
            ]
            if noted and args.filtres_annees and len(args.filtres_annees) > 1:
                notes.append(
                    "Certains pays sélectionnés n'ont pas de ligne pour toutes les années demandées : "
                    + ", ".join(noted)
                    + ". Les années manquantes ne doivent pas être interprétées comme un score nul."
                )
            elif noted and not args.filtres_annees:
                notes.append(
                    "Certains pays sélectionnés ont des années manquantes : " + ", ".join(noted) + "."
                )

        return frame, notes

    # ------------------------------------------------------------------- public
    def get_data(self, args: GetDataArgs) -> dict[str, Any]:
        frame, notes = self._apply_filters(args)

        group_cols = list(dict.fromkeys(args.groupe_par or []))
        colonnes = list(dict.fromkeys(args.colonnes or []))
        metrics = args.metriques or []

        if group_cols:
            if colonnes:
                raise QueryError(
                    "N'utilisez pas colonnes et groupe_par en même temps. "
                    "Avec groupe_par, indiquez les colonnes de regroupement et les métriques à calculer."
                )
            unknown_group = [c for c in group_cols if c not in COLONNES_GROUPEMENT]
            if unknown_group:
                raise QueryError(
                    f"Colonne(s) de regroupement invalide(s) : {unknown_group}. "
                    f"Valeurs autorisées : {COLONNES_GROUPEMENT}."
                )
            if not metrics:
                raise QueryError(
                    "Indiquez au moins une métrique dans metriques (colonne numérique + agrégat) quand vous utilisez groupe_par."
                )

            for metric in metrics:
                if metric.colonne not in COLONNES_NUMERIQUES:
                    raise QueryError(
                        f"La métrique '{metric.colonne}' n'est pas numérique. "
                        f"Colonnes acceptées : {COLONNES_NUMERIQUES}."
                    )

            named_aggs: dict[str, tuple[str, str]] = {}
            for metric in metrics:
                out_name = f"{metric.colonne}_{metric.agregat}"
                if out_name in named_aggs:
                    raise QueryError(f"Métrique en double : {out_name}.")
                named_aggs[out_name] = (metric.colonne, AGREGATIONS[metric.agregat])

            grouped = (
                frame.groupby(group_cols, dropna=False, sort=False, observed=True)
                .agg(**named_aggs)
                .reset_index()
            )
            # ``count`` via named aggregation excludes nulls of the target column,
            # which is what we want (the dataset has no missing values anyway).
            result = grouped

            if args.tri_colonne:
                if args.tri_colonne not in result.columns:
                    raise QueryError(
                        f"tri_colonne '{args.tri_colonne}' absente du résultat. "
                        f"Colonnes du résultat : {list(result.columns)}."
                    )
                result = result.sort_values(args.tri_colonne, ascending=args.tri_ordre == "asc")
            else:
                result = result.sort_values(group_cols, ascending=True)
            result = result.reset_index(drop=True)
            mode = "agrege"
        else:
            if metrics:
                raise QueryError(
                    "metriques nécessite groupe_par. Sans regroupement, utilisez colonnes pour choisir les lignes brutes."
                )
            requested = colonnes or list(COLONNES)
            unknown_cols = [c for c in requested if c not in COLONNES]
            if unknown_cols:
                raise QueryError(
                    f"Colonne(s) inconnue(s) : {unknown_cols}. Colonnes disponibles : {COLONNES}."
                )

            result = frame.copy()
            if args.tri_colonne:
                if args.tri_colonne not in COLONNES:
                    raise QueryError(
                        f"tri_colonne inconnue : '{args.tri_colonne}'. Colonnes disponibles : {COLONNES}."
                    )
                result = result.sort_values(args.tri_colonne, ascending=args.tri_ordre == "asc", kind="mergesort")
            else:
                result = result.sort_values(
                    ["annee", "rang"], ascending=[False, True], kind="mergesort"
                )
            result = result[requested].reset_index(drop=True)
            mode = "brut"

        total_rows = int(len(result))
        truncated = total_rows > args.limite
        result = result.head(args.limite).reset_index(drop=True)
        if truncated:
            notes.append(
                f"Résultat tronqué : {args.limite} lignes renvoyées sur {total_rows}. "
                "Affinez les filtres, ou augmentez limite, avant de généraliser le graphique."
            )

        if result.empty:
            notes.append("Aucune ligne ne correspond aux filtres. Vérifiez l'année, le pays ou la région.")

        dataset_id = f"ds_{uuid.uuid4().hex[:16]}"
        csv_path = self.datasets_dir / f"{dataset_id}.csv"
        result.to_csv(csv_path, index=False, encoding="utf-8-sig")

        response: dict[str, Any] = {
            "dataset_id": dataset_id,
            "mode": mode,
            "nb_lignes": int(len(result)),
            "nb_lignes_avant_limite": total_rows,
            "tronque": truncated,
            "colonnes": [str(c) for c in result.columns],
            "apercu": _json_records(result.head(10)),
            "statistiques": _dataframe_stats(result),
            "csv_url": f"/api/datasets/{dataset_id}/csv",
        }
        if notes:
            response["avertissements"] = notes
        return response
