from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .data import (
    COLONNES,
    COLONNES_COMPOSANTES,
    COLONNES_GROUPEMENT,
    COLONNES_NUMERIQUES,
    HappinessData,
)
from .executor import ExecutorService
from .queries import GetDataArgs, QueryError, QueryService
from .store import Store


class ToolError(Exception):
    """Error returned to the model as a tool result so it can adapt."""


class RenderChartArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dataset_id: str = Field(min_length=3, max_length=40)
    titre: str = Field(min_length=2, max_length=160)
    code: str = Field(min_length=5, max_length=20_000)


class PresentAnswerArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    chart_id: str = Field(min_length=3, max_length=40)
    titre: str = Field(min_length=2, max_length=160)
    explication: str = Field(min_length=10, max_length=8000)


def _definition(col: str, definition: str) -> str:
    return definition


def build_tools_schema(data: HappinessData) -> list[dict[str, Any]]:
    """OpenAI-compatible function schemas for the three agent tools."""
    return [
        {
            "type": "function",
            "function": {
                "name": "get_data",
                "description": (
                    "Lit le jeu de données du bonheur mondial et matérialise un extrait sous un dataset_id. "
                    "C'est le seul outil pour obtenir des données ; le code de graphique ne lit jamais de fichier. "
                    "Deux modes : (1) lignes brutes en choisissant colonnes, filtres, tri et limite ; "
                    "(2) agrégats en choisissant groupe_par, metriques, tri et limite. "
                    "N'utilisez pas colonnes et metriques en même temps. "
                    "Renvoyez ensuite le dataset_id à render_chart. Le résultat est tronqué à limite (défaut 300) et le signale."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "colonnes": {
                            "type": "array",
                            "items": {"type": "string", "enum": COLONNES},
                            "description": "Mode brut : colonnes à renvoyer (par défaut toutes). Incompatible avec groupe_par/metriques.",
                        },
                        "filtres_annees": {
                            "type": "array",
                            "items": {"type": "integer", "enum": data.years},
                            "description": "Années à conserver, parmi 2019 à 2025.",
                        },
                        "filtres_pays": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Noms de pays en français (ou code ISO-3). Exemple : [\"France\", \"Japon\"]. Insensible à la casse et aux accents.",
                        },
                        "filtres_regions": {
                            "type": "array",
                            "items": {"type": "string", "enum": data.regions},
                            "description": "Régions à conserver. Exemple : [\"Europe de l'Ouest\"].",
                        },
                        "groupe_par": {
                            "type": "array",
                            "items": {"type": "string", "enum": COLONNES_GROUPEMENT},
                            "description": "Mode agrégé : colonnes de regroupement (pays, annee, region, iso3). Exige metriques.",
                        },
                        "metriques": {
                            "type": "array",
                            "description": "Mode agrégé : métriques à calculer. Exemple : [{\"colonne\": \"score\", \"agregat\": \"moyenne\"}].",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "colonne": {"type": "string", "enum": COLONNES_NUMERIQUES},
                                    "agregat": {
                                        "type": "string",
                                        "enum": ["moyenne", "somme", "minimum", "maximum", "mediane", "nombre"],
                                    },
                                },
                                "required": ["colonne", "agregat"],
                            },
                        },
                        "tri_colonne": {
                            "type": "string",
                            "description": "Colonne de tri du résultat. En mode agrégé, utilisez le nom de sortie : {colonne}_{agregat}, ex. score_moyenne.",
                        },
                        "tri_ordre": {
                            "type": "string",
                            "enum": ["asc", "desc"],
                            "description": "Ordre de tri (défaut asc). Utilisez desc pour un classement.",
                        },
                        "limite": {
                            "type": "integer",
                            "minimum": 1,
                            "maximum": 2000,
                            "description": "Nombre maximum de lignes renvoyées (défaut 300, max 2000).",
                        },
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "render_chart",
                "description": (
                    "Exécute du code Plotly Python sur le DataFrame `df` issu de get_data (variable déjà chargée, colonnes = celles du dataset_id). "
                    "Le code doit construire une figure interactive dans une variable `fig` (Plotly Express ou graph_objects), sans fig.show(), sans lecture de fichier, sans réseau, sans plotly.io. "
                    "Le thème visuel est appliqué automatiquement : ne définissez pas template. "
                    "En cas de succès, renvoie chart_id, les avertissements et les statistiques imprimées (stdout) ; en cas d'échec, renvoie l'erreur à corriger. "
                    "Après succès, appelez present_answer avec ce chart_id."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "dataset_id": {"type": "string", "description": "Identifiant renvoyé par get_data."},
                        "titre": {
                            "type": "string",
                            "description": "Titre du graphique en français, affiché au-dessus de la figure (ne le remettez pas dans layout.title).",
                        },
                        "code": {
                            "type": "string",
                            "description": (
                                "Code Python complet. Imports autorisés : plotly.express, plotly.graph_objects, plotly.subplots, pandas, numpy, math, statistics, json. "
                                "Exemple :\nimport plotly.express as px\nfig = px.bar(df, x='score', y='pays', orientation='h')\nfig.update_layout(height=480, xaxis_title='Score', yaxis_title='Pays')\nprint(df['score'].max())"
                            ),
                        },
                    },
                    "required": ["dataset_id", "titre", "code"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "present_answer",
                "description": (
                    "Termine la réponse : affiche le graphique validé et votre explication en français. "
                    "À appeler une seule fois, après le succès de render_chart, avec un chart_id créé dans ce tour. "
                    "L'explication doit être fondée uniquement sur les données et sorties d'outils de ce tour."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "chart_id": {"type": "string", "description": "Identifiant du graphique renvoyé par render_chart."},
                        "titre": {"type": "string", "description": "Titre final en français."},
                        "explication": {
                            "type": "string",
                            "description": (
                                "Explication en français, en markdown simple : 2 à 4 courts paragraphes ou une courte liste. "
                                "Commencez par ce que montre le graphique, donnez 2 à 3 enseignements clés avec les valeurs exactes, puis une nuance de lecture (échelle, intervalle de confiance, années manquantes, corrélation n'est pas causalité)."
                            ),
                        },
                    },
                    "required": ["chart_id", "titre", "explication"],
                },
            },
        },
    ]


@dataclass
class ToolRuntime:
    """Per-turn tool dispatcher. Also records charts created during the current turn."""

    data: HappinessData
    queries: QueryService
    executor: ExecutorService
    store: Store
    session_id: str
    charts_created: dict[str, dict[str, Any]] = field(default_factory=dict)
    get_data_calls: int = 0
    render_attempts: int = 0

    def dispatch(self, name: str, raw_arguments: str) -> dict[str, Any]:
        import json

        try:
            arguments = json.loads(raw_arguments) if raw_arguments and raw_arguments.strip() else {}
        except json.JSONDecodeError as exc:
            return {"ok": False, "erreur": f"Arguments JSON invalides : {exc}. Réessayez avec un objet JSON valide."}
        if not isinstance(arguments, dict):
            return {"ok": False, "erreur": "Les arguments doivent être un objet JSON."}

        handlers = {
            "get_data": self._get_data,
            "render_chart": self._render_chart,
            "present_answer": self._present_answer,
        }
        handler = handlers.get(name)
        if handler is None:
            return {"ok": False, "erreur": f"Outil inconnu : {name}. Outils disponibles : get_data, render_chart, present_answer."}
        try:
            return handler(arguments)
        except ValidationError as exc:
            details = "; ".join(f"{'.'.join(str(p) for p in err['loc'])}: {err['msg']}" for err in exc.errors())
            return {"ok": False, "erreur": f"Arguments invalides pour {name} : {details}"}
        except (QueryError, ToolError) as exc:
            return {"ok": False, "erreur": str(exc)}
        except Exception as exc:  # keep the agent loop alive on unexpected tool bugs
            return {"ok": False, "erreur": f"Erreur interne de l'outil {name} : {type(exc).__name__}: {exc}"}

    # ------------------------------------------------------------------ tools
    def _get_data(self, arguments: dict[str, Any]) -> dict[str, Any]:
        args = GetDataArgs.model_validate(arguments)
        self.get_data_calls += 1
        result = self.queries.get_data(args)
        # The preview already lets the model judge content; the dataset stays server-side.
        return {"ok": True, **result}

    def _render_chart(self, arguments: dict[str, Any]) -> dict[str, Any]:
        args = RenderChartArgs.model_validate(arguments)
        self.render_attempts += 1
        csv_path = self.queries.dataset_path(args.dataset_id)
        outcome = self.executor.run(csv_path, args.code)
        if not outcome.get("ok"):
            return {
                "ok": False,
                "erreur": outcome.get("error", "Le graphique n'a pas pu être généré."),
                "type_erreur": outcome.get("error_type", "Erreur"),
                "traceback": (outcome.get("traceback") or "")[:2500],
                "stdout": (outcome.get("stdout") or "")[:1500],
                "conseil": "Corrigez le code à partir de l'erreur puis rappelez render_chart avec le même dataset_id.",
            }

        chart_id = f"ch_{uuid.uuid4().hex[:16]}"
        figure = outcome["figure"]
        self.store.save_chart(
            chart_id=chart_id,
            session_id=self.session_id,
            title=args.titre.strip(),
            code=args.code,
            dataset_id=args.dataset_id,
            figure=figure,
        )
        chart = {
            "id": chart_id,
            "title": args.titre.strip(),
            "code": args.code,
            "dataset_id": args.dataset_id,
            "figure": figure,
            "csv_url": f"/api/datasets/{args.dataset_id}/csv",
        }
        self.charts_created[chart_id] = chart

        warnings = outcome.get("warnings") or []
        stdout_text = outcome.get("stdout") or ""
        return {
            "ok": True,
            "chart_id": chart_id,
            "titre": args.titre.strip(),
            "avertissements": warnings,
            "statistiques_imprimees": stdout_text[:4000],
            "message": "Graphique interactif créé et validé. Appelez maintenant present_answer avec ce chart_id, le titre final et l'explication en français.",
        }

    def _present_answer(self, arguments: dict[str, Any]) -> dict[str, Any]:
        args = PresentAnswerArgs.model_validate(arguments)
        chart = self.charts_created.get(args.chart_id)
        if chart is None:
            raise ToolError(
                "chart_id inconnu pour ce tour. Utilisez le chart_id renvoyé par render_chart dans ce même tour ; "
                "un graphique d'un tour précédent ne peut pas être présenté à nouveau."
            )
        return {
            "ok": True,
            "chart_id": args.chart_id,
            "titre": args.titre.strip(),
            "explication": args.explication.strip(),
        }
