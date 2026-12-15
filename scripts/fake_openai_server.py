"""Fake OpenAI-compatible chat-completions server for local development tests.

It is NOT part of the product: it lets us exercise the real agent loop, tool
execution, SSE streaming and React UI without a paid model endpoint.

Usage:
    python scripts/fake_openai_server.py
    # then start the backend with OPENAI_BASE_URL=http://127.0.0.1:4010/v1
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import time
import unicodedata
import uuid
from typing import Any

import uvicorn
from fastapi import FastAPI, Request

app = FastAPI()

# Slow-model simulation: e.g. FAKE_LLM_DELAY_SECONDS=35 makes every call from
# FAKE_LLM_DELAY_FROM_CALL (default 2, i.e. after the first tool call) wait 35 s.
# Used to check that SSE streams survive long silences through the Next.js proxy.
DELAY_SECONDS = float(os.environ.get("FAKE_LLM_DELAY_SECONDS", "0") or 0)
DELAY_FROM_CALL = int(os.environ.get("FAKE_LLM_DELAY_FROM_CALL", "2") or 2)
_call_counter = 0


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    return text.lower()


def extract_year(text: str, default: int = 2025) -> int:
    match = re.search(r"\b(2019|2020|2021|2022|2023|2024|2025)\b", text)
    return int(match.group(1)) if match else default


COUNTRIES = {
    "france": "France",
    "danemark": "Danemark",
    "japon": "Japon",
    "finlande": "Finlande",
    "islande": "Islande",
    "suède": "Suède",
    "suede": "Suède",
    "norvège": "Norvège",
    "norvege": "Norvège",
    "états-unis": "États-Unis",
    "etats-unis": "États-Unis",
    "allemagne": "Allemagne",
    "espagne": "Espagne",
    "italie": "Italie",
    "canada": "Canada",
    "brésil": "Brésil",
    "bresil": "Brésil",
    "inde": "Inde",
    "chine": "Chine",
    "costa rica": "Costa Rica",
}


def classify(user: str) -> dict[str, Any]:
    low = normalize(user)
    year = extract_year(user)
    found = [fr for key, fr in COUNTRIES.items() if key in low]
    found = list(dict.fromkeys(found))

    if "decompose" in low or "décompose" in low:
        country = found[0] if found else "Finlande"
        return {"kind": "decomposition", "year": year, "country": country}
    if "region" in low:
        return {"kind": "regions", "year": year, "top": 10 if "10" in low else None}
    if any(word in low for word in ("evolu", "depuis", "augment", "progress", "baisse")):
        countries = found[:3] if found else ["France", "Danemark", "Japon"]
        return {"kind": "trend", "countries": countries, "year": year}
    return {"kind": "top", "year": year, "top": 10 if "10" in low else 5}


def tool_call(call_id: str, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(arguments, ensure_ascii=False)},
    }


def get_data_args(spec: dict[str, Any]) -> dict[str, Any]:
    kind = spec["kind"]
    year = spec["year"]
    if kind == "regions":
        return {
            "filtres_annees": [year],
            "groupe_par": ["region"],
            "metriques": [{"colonne": "score", "agregat": "moyenne"}],
            "tri_colonne": "score_moyenne",
            "tri_ordre": "desc",
            "limite": 10,
        }
    if kind == "trend":
        return {
            "filtres_pays": spec["countries"],
            "colonnes": ["pays", "annee", "score"],
            "tri_colonne": "pays",
            "tri_ordre": "asc",
            "limite": 300,
        }
    if kind == "decomposition":
        return {
            "filtres_annees": [year],
            "filtres_pays": [spec["country"]],
            "colonnes": ["pays", "annee", "score", "pib", "soutien", "sante", "liberte", "generosite", "corruption", "dystopia"],
            "limite": 10,
        }
    return {
        "filtres_annees": [year],
        "groupe_par": ["pays"],
        "metriques": [{"colonne": "score", "agregat": "moyenne"}],
        "tri_colonne": "score_moyenne",
        "tri_ordre": "desc",
        "limite": spec.get("top") or 10,
    }


def chart_title(spec: dict[str, Any]) -> str:
    kind = spec["kind"]
    if kind == "regions":
        return f"Score moyen de bonheur par région en {spec['year']}"
    if kind == "trend":
        return f"Évolution du score de bonheur : {', '.join(spec['countries'])}"
    if kind == "decomposition":
        return f"Décomposition du score de {spec['country']} en {spec['year']}"
    return f"Les {spec.get('top') or 10} pays les plus heureux en {spec['year']}"


def chart_code(spec: dict[str, Any]) -> str:
    kind = spec["kind"]
    year = spec["year"]
    if kind == "top":
        return """import plotly.express as px

top = df.sort_values("score_moyenne", ascending=True)
fig = px.bar(
    top,
    x="score_moyenne",
    y="pays",
    orientation="h",
    text="score_moyenne",
    color="score_moyenne",
    color_continuous_scale=["#BFD8B8", "#1F6F5C"],
    labels={"score_moyenne": "Score moyen de bonheur (/ 8)", "pays": "Pays"},
)
fig.update_layout(
    height=510,
    coloraxis_showscale=False,
    margin=dict(l=24, r=72, t=18, b=56),
    xaxis=dict(range=[0, 8.6], dtick=1),
    yaxis_title="Pays",
)
fig.update_traces(
    texttemplate="%{text:.2f}",
    textposition="outside",
    cliponaxis=False,
    hovertemplate="<b>%{y}</b><br>Score : %{x:.3f}<extra></extra>",
)
print(f"Premier={top.iloc[-1]['pays']}|{top.iloc[-1]['score_moyenne']:.3f}")
print(f"Deuxieme={top.iloc[-2]['pays']}|{top.iloc[-2]['score_moyenne']:.3f}")
print(f"Troisieme={top.iloc[-3]['pays']}|{top.iloc[-3]['score_moyenne']:.3f}")
print(f"Dernier={top.iloc[0]['pays']}|{top.iloc[0]['score_moyenne']:.3f}")
"""
    if kind == "regions":
        return """import plotly.express as px

regions = df.sort_values("score_moyenne", ascending=True)
fig = px.bar(
    regions,
    x="score_moyenne",
    y="region",
    orientation="h",
    text="score_moyenne",
    color="region",
    color_discrete_sequence=["#1F6F5C", "#2E8A73", "#4FA08B", "#79B5A2", "#F2B33D", "#F6C463", "#E9A12F", "#D8673F", "#C57A59", "#9BB2A6"],
    labels={"score_moyenne": "Score moyen de bonheur (/ 8)", "region": "Région"},
)
fig.update_layout(
    height=520,
    showlegend=False,
    margin=dict(l=24, r=72, t=18, b=56),
    xaxis=dict(range=[0, 8.3], dtick=1),
    yaxis_title="Région",
)
fig.update_traces(
    texttemplate="%{text:.2f}",
    textposition="outside",
    cliponaxis=False,
    hovertemplate="<b>%{y}</b><br>Score moyen : %{x:.3f}<extra></extra>",
)
print(f"Premiere={regions.iloc[-1]['region']}|{regions.iloc[-1]['score_moyenne']:.3f}")
print(f"Deuxieme={regions.iloc[-2]['region']}|{regions.iloc[-2]['score_moyenne']:.3f}")
print(f"Troisieme={regions.iloc[-3]['region']}|{regions.iloc[-3]['score_moyenne']:.3f}")
print(f"Derniere={regions.iloc[0]['region']}|{regions.iloc[0]['score_moyenne']:.3f}")
"""
    if kind == "trend":
        return """import plotly.express as px

pivot = df.pivot_table(index="annee", columns="pays", values="score", aggfunc="mean").sort_index()
fig = px.line(
    pivot,
    markers=True,
    color_discrete_sequence=["#1F6F5C", "#F2B33D", "#D8673F", "#3E7CB1"],
    labels={"value": "Score de bonheur (/ 8)", "annee": "Année", "variable": "Pays"},
)
fig.update_layout(
    height=480,
    hovermode="x unified",
    legend_title_text="",
    margin=dict(l=64, r=28, t=52, b=56),
    xaxis=dict(dtick=1),
    yaxis_title="Score de bonheur (/ 8)",
)
fig.update_traces(line=dict(width=2.6), marker=dict(size=7))
for col in pivot.columns:
    series = pivot[col].dropna()
    print(f"{col}: {int(series.index[0])}={series.iloc[0]:.3f}, {int(series.index[-1])}={series.iloc[-1]:.3f}, delta={series.iloc[-1]-series.iloc[0]:+.3f}")
"""
    country = spec["country"].replace('"', "")
    return f"""import pandas as pd
import plotly.express as px

components = {{
    "pib": "PIB par habitant",
    "soutien": "Soutien social",
    "sante": "Santé",
    "liberte": "Liberté",
    "generosite": "Générosité",
    "corruption": "Corruption perçue",
    "dystopia": "Référence Dystopia et résidu",
}}
row = df.iloc[0]
parts = pd.DataFrame({{"Composante": list(components.values()), "Points de score": [float(row[key]) for key in components]}})
parts = parts.sort_values("Points de score", ascending=True)
fig = px.bar(
    parts,
    x="Points de score",
    y="Composante",
    orientation="h",
    text="Points de score",
    color="Composante",
    color_discrete_sequence=["#1F6F5C", "#2E8A73", "#4FA08B", "#79B5A2", "#F2B33D", "#F6C463", "#D8673F"],
    labels={{"Points de score": "Contribution au score (points)", "Composante": ""}},
)
fig.update_layout(
    height=450,
    showlegend=False,
    margin=dict(l=24, r=64, t=18, b=56),
    xaxis=dict(range=[0, 2.25]),
    yaxis_title="",
)
fig.update_traces(
    texttemplate="%{{text:.2f}}",
    textposition="outside",
    cliponaxis=False,
    hovertemplate="<b>%{{y}}</b><br>Contribution : %{{x:.3f}} point<extra></extra>",
)
print(f"Pays={{row['pays']}}|Score={{float(row['score']):.3f}}|PIB={{float(row['pib']):.3f}}|Soutien={{float(row['soutien']):.3f}}|Sante={{float(row['sante']):.3f}}|Liberte={{float(row['liberte']):.3f}}|Corruption={{float(row['corruption']):.3f}}|Dystopia={{float(row['dystopia']):.3f}}")
"""


def build_explanation(spec: dict[str, Any], stats: str) -> str:
    values: dict[str, str] = {}
    rows: list[list[str]] = []
    for line in stats.strip().splitlines():
        if "=" in line and "|" in line:
            head, tail = line.split("=", 1)
            if "=" in tail:
                # "Pays=Finlande|Score=7.764|PIB=..." style lines.
                for part in line.split("|"):
                    if "=" in part:
                        key, val = part.split("=", 1)
                        values[key.strip()] = val.strip()
            else:
                # "Premier=Finlande|7.764" style lines.
                values[head.strip()] = tail.strip()

    kind = spec["kind"]

    def pair(label: str, fallback: tuple[str, str]) -> tuple[str, str]:
        raw = values.get(label, "")
        if "|" in raw:
            name, value = raw.split("|", 1)
            return name.strip(), value.strip().replace(".", ",")
        return fallback

    if kind == "top":
        year = spec["year"]
        p1, s1 = pair("Premier", ("Finlande", "7,764"))
        p2, s2 = pair("Deuxieme", ("Islande", "7,540"))
        p3, s3 = pair("Troisieme", ("Danemark", "7,539"))
        pl, sl = pair("Dernier", ("Suisse", "7,063"))
        top_n = spec.get("top") or 5
        gap = abs(float(s1.replace(",", ".")) - float(sl.replace(",", ".")))
        gap_text = f"{gap:.2f}".replace(".", ",")
        return (
            f"Ce graphique classe les {top_n} pays les plus heureux en {year} selon leur score moyen de bonheur, "
            "sur une échelle qui va de 0 à 8.\n\n"
            f"- **{p1}** arrive en tête avec un score de {s1}, devant {p2} ({s2}) et {p3} ({s3}).\n"
            f"- Le {top_n}e pays affiché, {pl}, obtient {sl}, soit un écart de {gap_text} point avec le premier.\n"
            "- Le haut du classement reste donc resserré, même si les barres partent bien de zéro.\n\n"
            "À lire avec prudence : les scores sont des moyennes arrondies et le classement dépend des pays présents dans l’édition cette année-là."
        )
    if kind == "regions":
        p1, s1 = pair("Premiere", ("Océanie", "6,956"))
        p2, s2 = pair("Deuxieme", ("Europe de l’Ouest", "6,845"))
        p3, s3 = pair("Troisieme", ("Amérique du Nord", "6,779"))
        pl, sl = pair("Derniere", ("Asie du Sud", "4,055"))
        gap = abs(float(s1.replace(",", ".")) - float(sl.replace(",", ".")))
        gap_text = f"{gap:.2f}".replace(".", ",")
        return (
            f"Ce graphique compare le score moyen de bonheur des dix régions du monde en {spec['year']}.\n\n"
            f"- **{p1}** arrive en tête avec une moyenne de {s1}, devant {p2} ({s2}) et {p3} ({s3}).\n"
            f"- La région {pl} ferme la marche avec {sl}, soit un écart de {gap_text} point avec la première région.\n\n"
            "Ces moyennes régionales masquent de fortes disparités internes : un pays très bien classé peut côtoyer des pays très mal classés dans une même région. "
            "Le nombre de pays couverts varie aussi d’une région à l’autre."
        )
    if kind == "trend":
        lines = []
        for country in spec["countries"]:
            for line in stats.strip().splitlines():
                if line.startswith(country + ":"):
                    lines.append(line)
        bullets = "\n".join(f"- {line}" for line in lines) or "- Données d’évolution disponibles pour les pays sélectionnés."
        return (
            f"Ce graphique retrace l’évolution du score de bonheur de {', '.join(spec['countries']).lower()} entre 2019 et 2025.\n\n"
            "Chaque courbe représente un pays et chaque point une édition du rapport :\n\n"
            f"{bullets}\n\n"
            "L’axe vertical ne part pas de zéro : il est cadré sur les valeurs observées pour rendre les évolutions lisibles, "
            "ce qui amplifie visuellement les écarts. L’édition 2022 compte moins de pays, mais les trois pays suivis ici sont bien présents chaque année."
        )
    return (
        f"Ce graphique décompose le score de bonheur de {spec['country']} en {spec['year']} en contributions, mesurées en points de score.\n\n"
        "Les contributions les plus importantes sont le PIB par habitant, le soutien social et la référence Dystopia, "
        "tandis que la générosité et la liberté de faire ses choix de vie pèsent moins lourd. "
        "La somme de ces sept contributions retrouve le score global publié pour le pays.\n\n"
        "Attention : ces barres ne représentent pas des indicateurs bruts. La contribution « corruption » mesure la perception de la corruption : "
        "plus elle est élevée, plus la corruption perçue est faible."
    )


def response(message: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": f"chatcmpl-{uuid.uuid4().hex[:12]}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": "fake-model",
        "choices": [
            {
                "index": 0,
                "message": message,
                "finish_reason": "tool_calls" if message.get("tool_calls") else "stop",
            }
        ],
        "usage": {"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150},
    }


@app.post("/v1/chat/completions")
async def chat_completions(request: Request) -> dict[str, Any]:
    global _call_counter
    body = await request.json()
    messages: list[dict[str, Any]] = body.get("messages", [])
    _call_counter += 1
    if DELAY_SECONDS > 0 and _call_counter >= DELAY_FROM_CALL:
        await asyncio.sleep(DELAY_SECONDS)

    last_user_index = max(i for i, m in enumerate(messages) if m.get("role") == "user")
    user = str(messages[last_user_index].get("content") or "")
    tail = messages[last_user_index + 1 :]
    spec = classify(user)
    if spec["kind"] == "top":
        # Follow-up memory: "Et en 2020 ?" keeps the size of the previous ranking.
        low = normalize(user)
        if not any(token in low for token in ("10", "dix", "cinq", "5")):
            for message in reversed(messages[:last_user_index]):
                if message.get("role") != "user":
                    continue
                previous = normalize(str(message.get("content") or ""))
                if "10" in previous or "dix" in previous:
                    spec["top"] = 10
                    break

    tool_messages = [m for m in tail if m.get("role") == "tool"]
    assistant_tool_messages = [m for m in tail if m.get("role") == "assistant" and m.get("tool_calls")]

    if not assistant_tool_messages:
        call = tool_call(f"call_{uuid.uuid4().hex[:8]}", "get_data", get_data_args(spec))
        return response({"role": "assistant", "content": None, "tool_calls": [call]})

    last_tool_name = assistant_tool_messages[-1]["tool_calls"][0]["function"]["name"]
    last_tool_result = json.loads(tool_messages[-1]["content"]) if tool_messages else {}

    if last_tool_name == "get_data":
        if not last_tool_result.get("ok"):
            return response({"role": "assistant", "content": "Je n’ai pas trouvé ces données dans le jeu de données."})
        call = tool_call(
            f"call_{uuid.uuid4().hex[:8]}",
            "render_chart",
            {
                "dataset_id": last_tool_result["dataset_id"],
                "titre": chart_title(spec),
                "code": chart_code(spec),
            },
        )
        return response({"role": "assistant", "content": None, "tool_calls": [call]})

    if last_tool_name == "render_chart":
        if not last_tool_result.get("ok"):
            # One deterministic correction for a common mistake, otherwise stop.
            return response({"role": "assistant", "content": "Je n’ai pas réussi à construire ce graphique."})
        call = tool_call(
            f"call_{uuid.uuid4().hex[:8]}",
            "present_answer",
            {
                "chart_id": last_tool_result["chart_id"],
                "titre": chart_title(spec),
                "explication": build_explanation(spec, last_tool_result.get("statistiques_imprimees", "")),
            },
        )
        return response({"role": "assistant", "content": None, "tool_calls": [call]})

    return response({"role": "assistant", "content": "Voici ce que montrent les données."})


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=4010, log_level="warning")
