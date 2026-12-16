"""Backend test suite for L'Indice.

Run from the ``backend`` directory:
    python -m unittest discover -s tests -v

The tests never call a real model: the agent tests use a scripted fake LLM.
"""

from __future__ import annotations

import asyncio
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from typing import Any, Callable

from fastapi.testclient import TestClient

from app.agent import HappinessAgent
from app.config import Settings
from app.data import HappinessData
from app.executor import ExecutorService
from app.explorer import build_explorer_payload
from app.main import SSE_HEARTBEAT, _sse_event_stream, create_app
from app.queries import GetDataArgs, QueryError, QueryService
from app.store import Store

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_PATH = PROJECT_ROOT / "bonheur-mondial-2019-2025_clean.csv"


def make_settings(tmp: Path, **overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "openai_api_key": "test-key",
        "openai_model": "fake-model",
        "data_path": DATA_PATH,
        "artifacts_dir": tmp,
        "llm_temperature": 0.2,
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


class TempDirTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = Path(tempfile.mkdtemp(prefix="lindice-test-"))
        self.addCleanup(lambda: shutil.rmtree(self._tmp, ignore_errors=True))


# ---------------------------------------------------------------------------
# Data layer
# ---------------------------------------------------------------------------


class DataLayerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.data = HappinessData(DATA_PATH)

    def test_dataset_facts(self) -> None:
        meta = self.data.metadata()
        self.assertEqual(meta["nb_lignes"], 1015)
        self.assertEqual(meta["nb_pays"], 155)
        self.assertEqual(meta["annees"], [2019, 2020, 2021, 2022, 2023, 2024, 2025])
        self.assertEqual(meta["nb_regions"], 10)
        self.assertEqual(meta["pays_presents_toutes_annees"], 135)
        self.assertEqual(meta["pays_par_annee"]["2022"], 136)
        self.assertEqual(meta["pays_par_annee"]["2025"], 146)
        self.assertFalse(self.data.df.isna().any().any())
        self.assertEqual(self.data.df["pays"].nunique(), 155)

    def test_components_sum_to_score_and_eswatini(self) -> None:
        components = ["pib", "soutien", "sante", "liberte", "generosite", "corruption", "dystopia"]
        total = self.data.df[components].sum(axis=1)
        self.assertLess(float((total - self.data.df["score"]).abs().max()), 0.0031)

        swz = self.data.df[self.data.df["iso3"] == "SWZ"]
        self.assertEqual(set(swz["pays"]), {"Eswatini"})
        self.assertEqual(sorted(swz["annee"].tolist()), [2019, 2020, 2021, 2023, 2024, 2025])
        self.assertEqual(self.data.countries["SWZ"], "Eswatini")

    def test_country_resolution(self) -> None:
        isos, unknown, _ = self.data.resolve_countries(
            ["finlande", "JPN", "Etats-Unis", "côte d’ivoire", "République démocratique du Congo"]
        )
        self.assertEqual(unknown, [])
        self.assertEqual(isos, ["FIN", "JPN", "USA", "CIV", "COD"])

        # Original English names from the source file ("Finland", "Swaziland") still work.
        isos, unknown, _ = self.data.resolve_countries(["Finland", "Swaziland"])
        self.assertEqual((isos, unknown), (["FIN", "SWZ"], []))

        isos, unknown, suggestions = self.data.resolve_countries(["Finlandia", "Atlantide"])
        self.assertEqual(isos, [])
        self.assertEqual(unknown, ["Finlandia", "Atlantide"])
        self.assertTrue(suggestions)

    def test_overview(self) -> None:
        overview = self.data.overview()
        self.assertEqual(overview["meta"]["derniere_annee"], 2025)
        self.assertEqual(overview["meta"]["nb_pays_derniere_annee"], 146)
        self.assertEqual(len(overview["top_pays"]), 5)
        self.assertEqual(overview["top_pays"][0]["pays"], "Finlande")
        self.assertEqual(overview["top_pays"][0]["score"], 7.764)
        self.assertEqual([row["rang"] for row in overview["top_pays"]], [1, 2, 3, 4, 5])
        self.assertEqual(len(overview["exemples"]), 4)


class ExplorerPayloadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.payload = build_explorer_payload(HappinessData(DATA_PATH))

    def test_payload_shape(self) -> None:
        meta = self.payload["meta"]
        self.assertEqual(meta["nb_lignes"], 1015)
        self.assertEqual(meta["nb_pays"], 155)
        self.assertEqual(meta["derniere_annee"], 2025)
        self.assertEqual(meta["annees"], [2019, 2020, 2021, 2022, 2023, 2024, 2025])
        self.assertEqual(len(meta["regions"]), 10)
        self.assertEqual(len(meta["metriques"]), 11)
        self.assertEqual(len(self.payload["lignes"]), 1015)
        self.assertEqual(len(self.payload["pays"]), 155)

    def test_rows_are_compact_tuples_and_consistent(self) -> None:
        columns = self.payload["meta"]["colonnes"]
        self.assertEqual(len(columns), 13)
        for row in self.payload["lignes"]:
            self.assertEqual(len(row), len(columns))
        by_column = {name: index for index, name in enumerate(columns)}
        finland_2025 = next(
            row
            for row in self.payload["lignes"]
            if row[by_column["iso3"]] == "FIN" and row[by_column["annee"]] == 2025
        )
        self.assertEqual(finland_2025[by_column["score"]], 7.764)
        self.assertEqual(finland_2025[by_column["rang"]], 1)

    def test_countries_are_sorted_and_carry_regions(self) -> None:
        names = [country["nom"] for country in self.payload["pays"]]
        self.assertEqual(names, sorted(names))
        finland = next(country for country in self.payload["pays"] if country["iso3"] == "FIN")
        self.assertEqual(finland, {"iso3": "FIN", "nom": "Finlande", "region": "Europe de l'Ouest"})



# ---------------------------------------------------------------------------
# Query / get_data service
# ---------------------------------------------------------------------------


class QueryServiceTests(TempDirTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.data = HappinessData(DATA_PATH)
        self.queries = QueryService(self.data, self._tmp / "datasets")

    def test_raw_query_filters_and_writes_csv(self) -> None:
        result = self.queries.get_data(
            GetDataArgs(filtres_annees=[2025], filtres_pays=["finlande", "JPN"], colonnes=["pays", "annee", "score", "rang"])
        )
        self.assertEqual(result["mode"], "brut")
        self.assertEqual(result["nb_lignes"], 2)
        self.assertEqual(result["colonnes"], ["pays", "annee", "score", "rang"])
        self.assertFalse(result["tronque"])
        self.assertEqual(result["apercu"][0]["pays"], "Finlande")  # default sort: rang asc
        self.assertEqual(result["apercu"][1]["pays"], "Japon")
        path = self.queries.dataset_path(result["dataset_id"])
        self.assertTrue(path.exists())
        header = path.read_text(encoding="utf-8-sig").splitlines()[0]
        self.assertEqual(header, "pays,annee,score,rang")

    def test_grouped_query_regions(self) -> None:
        result = self.queries.get_data(
            GetDataArgs(
                filtres_annees=[2025],
                groupe_par=["region"],
                metriques=[{"colonne": "score", "agregat": "moyenne"}],  # type: ignore[list-item]
                tri_colonne="score_moyenne",
                tri_ordre="desc",
                limite=20,
            )
        )
        self.assertEqual(result["mode"], "agrege")
        self.assertEqual(result["nb_lignes"], 10)
        self.assertEqual(result["colonnes"], ["region", "score_moyenne"])
        # In 2025 the Oceania average (Australia, New Zealand, Pacific islands) leads.
        self.assertEqual(result["apercu"][0]["region"], "Océanie")
        self.assertEqual(result["apercu"][-1]["region"], "Asie du Sud")
        self.assertGreater(result["apercu"][0]["score_moyenne"], result["apercu"][-1]["score_moyenne"])
        expected_top = float(
            self.data.df[(self.data.df["annee"] == 2025) & (self.data.df["region"] == "Océanie")]["score"].mean()
        )
        self.assertAlmostEqual(result["apercu"][0]["score_moyenne"], round(expected_top, 4))
        self.assertEqual(result["apercu"][0]["score_moyenne"], 6.9555)
        self.assertEqual(result["apercu"][1], {"region": "Europe de l'Ouest", "score_moyenne": 6.8454})

    def test_truncation_is_flagged(self) -> None:
        result = self.queries.get_data(GetDataArgs(filtres_annees=[2025], limite=5))
        self.assertTrue(result["tronque"])
        self.assertEqual(result["nb_lignes"], 5)
        self.assertEqual(result["nb_lignes_avant_limite"], 146)
        self.assertTrue(any("tronqué" in note for note in result["avertissements"]))

    def test_missing_years_warning_for_eswatini(self) -> None:
        result = self.queries.get_data(
            GetDataArgs(filtres_pays=["Eswatini"], colonnes=["pays", "annee", "score"], limite=50)
        )
        self.assertEqual(result["nb_lignes"], 6)
        self.assertTrue(any("Eswatini" in note for note in result["avertissements"]))
        self.assertNotIn(2022, [row["annee"] for row in result["apercu"]])

    def test_query_errors(self) -> None:
        with self.assertRaisesRegex(QueryError, "Pays inconnu"):
            self.queries.get_data(GetDataArgs(filtres_pays=["Finlandia"]))
        with self.assertRaisesRegex(QueryError, "Année\\(s\\) inconnue"):
            self.queries.get_data(GetDataArgs(filtres_annees=[2030]))
        with self.assertRaisesRegex(QueryError, "en même temps"):
            self.queries.get_data(
                GetDataArgs(colonnes=["pays"], groupe_par=["pays"], metriques=[{"colonne": "score", "agregat": "moyenne"}])  # type: ignore[list-item]
            )
        with self.assertRaisesRegex(QueryError, "groupe_par"):
            self.queries.get_data(GetDataArgs(metriques=[{"colonne": "score", "agregat": "moyenne"}]))  # type: ignore[list-item]
        with self.assertRaisesRegex(QueryError, "tri_colonne"):
            self.queries.get_data(
                GetDataArgs(
                    groupe_par=["region"],
                    metriques=[{"colonne": "score", "agregat": "moyenne"}],  # type: ignore[list-item]
                    tri_colonne="score",
                )
            )
        with self.assertRaises(QueryError):
            self.queries.dataset_path("../../etc/passwd")
        with self.assertRaises(QueryError):
            self.queries.dataset_path("ds_deadbeefdeadbeef")

    def test_empty_result_is_explained(self) -> None:
        # Filters combine with AND: France is not in Oceania, so no row matches.
        result = self.queries.get_data(
            GetDataArgs(filtres_annees=[2025], filtres_pays=["France"], filtres_regions=["Océanie"])
        )
        self.assertEqual(result["nb_lignes"], 0)
        self.assertEqual(result["apercu"], [])
        self.assertTrue(any("Aucune ligne" in note for note in result["avertissements"]))


# ---------------------------------------------------------------------------
# Sandboxed chart executor
# ---------------------------------------------------------------------------


VALID_CODE = """import plotly.express as px

top = df.sort_values("score_moyenne", ascending=True)
fig = px.bar(top, x="score_moyenne", y="pays", orientation="h", text="score_moyenne")
fig.update_layout(height=480, xaxis_title="Score moyen (/ 8)", yaxis_title="Pays")
print(f"Premier={top.iloc[-1]['pays']}|{top.iloc[-1]['score_moyenne']:.3f}")
"""


class ExecutorTests(TempDirTestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.data = HappinessData(DATA_PATH)
        cls._shared = Path(tempfile.mkdtemp(prefix="lindice-exec-tests-"))
        queries = QueryService(cls.data, cls._shared)
        result = queries.get_data(
            GetDataArgs(
                filtres_annees=[2025],
                groupe_par=["pays"],
                metriques=[{"colonne": "score", "agregat": "moyenne"}],  # type: ignore[list-item]
                tri_colonne="score_moyenne",
                tri_ordre="desc",
                limite=5,
            )
        )
        cls.csv_path = queries.dataset_path(result["dataset_id"])

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls._shared, ignore_errors=True)

    def run_code(self, code: str, timeout: float = 20.0) -> dict[str, Any]:
        return ExecutorService(timeout, worker_path=Path(__file__).resolve().parents[1] / "app" / "executor_worker.py").run(
            self.csv_path, code
        )

    def test_valid_chart(self) -> None:
        result = self.run_code(VALID_CODE)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["figure"]["data"][0]["type"], "bar")
        self.assertEqual(result["figure"]["data"][0]["orientation"], "h")
        self.assertIn("Finlande", result["stdout"])
        self.assertEqual(result["warnings"], [])
        # The house theme (fonts, colours, template) is embedded in the figure.
        self.assertIn("Bricolage Grotesque", json.dumps(result["figure"]))
        self.assertEqual(result["figure"]["layout"]["height"], 480)

    def test_missing_axis_titles_produce_warnings(self) -> None:
        code = (
            'import plotly.express as px\n'
            'fig = px.bar(df, x="pays", y="score_moyenne")\n'
            'fig.update_xaxes(title=dict(text=""))\n'
            'fig.update_yaxes(title=dict(text=""))\n'
        )
        result = self.run_code(code)
        self.assertTrue(result["ok"], result)
        self.assertEqual(len(result["warnings"]), 2)
        self.assertTrue(all("Titre de l'axe" in warning for warning in result["warnings"]))

    def test_missing_figure_is_reported(self) -> None:
        result = self.run_code("x = 1 + 1\n")
        self.assertFalse(result["ok"])
        self.assertEqual(result["error_type"], "MissingFigure")

    def test_runtime_error_is_returned_for_self_correction(self) -> None:
        code = 'import plotly.express as px\nfig = px.bar(df, x="colonne_absente", y="pays")\n'
        result = self.run_code(code)
        self.assertFalse(result["ok"])
        self.assertIn("colonne_absente", result["error"])
        self.assertIn("Traceback", result["traceback"])

    def test_policy_rejections(self) -> None:
        forbidden = {
            "import os": "import os\nfig = None\n",
            "open()": 'open("secret.txt")\n',
            "getattr": 'getattr(df, "to_csv")()\n',
            "dunder": 'x = df.__class__\n',
            "fig.show": "import plotly.express as px\nfig = px.bar(df, x='pays', y='score_moyenne')\nfig.show()\n",
            "to_csv": 'df.to_csv("out.csv")\n',
            "np.savetxt": 'import numpy as np\nnp.savetxt("out.txt", df["score"].values)\n',
            "subprocess": "import subprocess\nsubprocess.run(['whoami'])\n",
            "réseau": "import requests\nrequests.get('http://example.com')\n",
            "write_html": 'import plotly.express as px\nfig = px.bar(df, x="pays", y="score_moyenne")\nfig.write_html("x.html")\n',
        }
        for label, code in forbidden.items():
            with self.subTest(label=label):
                result = self.run_code(code)
                self.assertFalse(result["ok"], label)
                self.assertEqual(result["error_type"], "CodeRejected", result)

    def test_timeout_interrupts_infinite_loop(self) -> None:
        result = ExecutorService(1.0).run(self.csv_path, "while True:\n    pass\n")
        self.assertFalse(result["ok"])
        self.assertEqual(result["error_type"], "Timeout")


# ---------------------------------------------------------------------------
# Store & conversation memory
# ---------------------------------------------------------------------------


class StoreTests(TempDirTestCase):
    def test_sessions_messages_and_chart_context(self) -> None:
        store = Store(self._tmp / "app.sqlite3")
        sid = store.ensure_session(None)
        self.assertTrue(sid.startswith("s_"))
        with self.assertRaises(ValueError):
            store.ensure_session("../bad id")

        store.add_message(sid, "user", "Compare les 10 pays les plus heureux en 2025.")
        store.save_chart(
            chart_id="ch_test",
            session_id=sid,
            title="Titre initial",
            code="fig = px.bar(df)",
            dataset_id="ds_0123456789abcdef",
            figure={"data": [{"type": "bar"}], "layout": {}},
        )
        store.update_chart_title("ch_test", "Les 10 pays les plus heureux en 2025")
        store.add_message(sid, "assistant", "Explication.", chart_id="ch_test")
        store.add_message(sid, "user", "Et en 2020 ?")

        session = store.get_session(sid)
        assert session is not None
        self.assertEqual(session["title"], "Compare les 10 pays les plus heureux en 2025.")
        self.assertEqual([m["role"] for m in session["messages"]], ["user", "assistant", "user"])
        chart = session["messages"][1]["chart"]
        self.assertEqual(chart["title"], "Les 10 pays les plus heureux en 2025")
        self.assertEqual(chart["csv_url"], "/api/datasets/ds_0123456789abcdef/csv")

        history = store.load_history(sid, limit=12)
        # A past chart is replayed as tool calls, so its code never appears as answer text.
        roles = [m["role"] for m in history]
        self.assertEqual(roles[:5], ["user", "assistant", "tool", "assistant", "tool"])
        arguments = history[1]["tool_calls"][0]["function"]["arguments"]
        self.assertIn("ds_0123456789abcdef", arguments)
        self.assertIn("fig = px.bar(df)", arguments)
        self.assertFalse(any("px.bar" in (m.get("content") or "") for m in history))
        limited = store.load_history(sid, limit=2)
        # The limit counts stored messages, so tool calls and results stay paired.
        self.assertEqual(limited[0]["role"], "assistant")
        self.assertEqual(limited[-1]["role"], "user")


# ---------------------------------------------------------------------------
# Agent loop & API (scripted fake LLM, no network)
# ---------------------------------------------------------------------------


Complete = Callable[[list[dict[str, Any]], list[dict[str, Any]]], dict[str, Any]]


class ScriptedLLM:
    """Returns a predefined sequence of assistant messages and records requests."""

    def __init__(self, steps: list[Complete | dict[str, Any]]):
        self.steps = list(steps)
        self.requests: list[list[dict[str, Any]]] = []

    async def complete(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> dict[str, Any]:
        self.requests.append(json.loads(json.dumps(messages, ensure_ascii=False)))
        step = self.steps.pop(0)
        if callable(step):
            return step(messages, tools)
        return step


def tool_call(call_id: str, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    return {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {"id": call_id, "type": "function", "function": {"name": name, "arguments": json.dumps(arguments, ensure_ascii=False)}}
        ],
    }


def last_tool_result(messages: list[dict[str, Any]]) -> dict[str, Any]:
    for message in reversed(messages):
        if message.get("role") == "tool":
            return json.loads(message["content"])
    raise AssertionError("Aucun résultat d'outil dans les messages")


TOP5_ARGS = {
    "filtres_annees": [2025],
    "groupe_par": ["pays"],
    "metriques": [{"colonne": "score", "agregat": "moyenne"}],
    "tri_colonne": "score_moyenne",
    "tri_ordre": "desc",
    "limite": 5,
}


def happy_path_steps(record: dict[str, Any]) -> list[Complete]:
    def get_data(_messages: list[dict[str, Any]], _tools: list[dict[str, Any]]) -> dict[str, Any]:
        return tool_call("call_1", "get_data", TOP5_ARGS)

    def render(messages: list[dict[str, Any]], _tools: list[dict[str, Any]]) -> dict[str, Any]:
        data = last_tool_result(messages)
        record["dataset_id"] = data["dataset_id"]
        return tool_call("call_2", "render_chart", {"dataset_id": data["dataset_id"], "titre": "Top 5 (brouillon)", "code": VALID_CODE})

    def present(messages: list[dict[str, Any]], _tools: list[dict[str, Any]]) -> dict[str, Any]:
        chart = last_tool_result(messages)
        record["chart_id"] = chart["chart_id"]
        return tool_call(
            "call_3",
            "present_answer",
            {"chart_id": chart["chart_id"], "titre": "Les cinq pays les plus heureux en 2025", "explication": "La **Finlande** domine ce classement."},
        )

    return [get_data, render, present]


def collect(agent: HappinessAgent, session_id: str | None, message: str) -> list[dict[str, Any]]:
    async def run() -> list[dict[str, Any]]:
        return [event async for event in agent.stream_turn(session_id, message)]

    return asyncio.run(run())


class AgentTests(TempDirTestCase):
    def build_agent(self, llm: ScriptedLLM, **overrides: Any) -> tuple[HappinessAgent, Store, Settings]:
        settings = make_settings(self._tmp, **overrides)
        settings.ensure_directories()
        data = HappinessData(DATA_PATH)
        store = Store(settings.db_path)
        agent = HappinessAgent(
            settings=settings,
            data=data,
            queries=QueryService(data, settings.datasets_dir),
            executor=ExecutorService(settings.chart_timeout_seconds),
            store=store,
            llm=llm,
        )
        return agent, store, settings

    def test_full_turn_and_follow_up_memory(self) -> None:
        record: dict[str, Any] = {}
        second_turn_view: dict[str, Any] = {}

        def first_step_of_turn_two(messages: list[dict[str, Any]], _tools: list[dict[str, Any]]) -> dict[str, Any]:
            second_turn_view["messages"] = messages
            return {"role": "assistant", "content": "En 2024, la Finlande reste en tête."}

        llm = ScriptedLLM([*happy_path_steps(record), first_step_of_turn_two])
        agent, store, _ = self.build_agent(llm)

        events = collect(agent, None, "Quels sont les 5 pays les plus heureux en 2025 ?")
        names = [event["event"] for event in events]
        self.assertEqual(names[0], "session")
        self.assertEqual(names[-3:], ["chart", "final", "done"])
        session_id = events[0]["data"]["session_id"]

        statuses = [e["data"] for e in events if e["event"] == "status"]
        self.assertEqual(statuses[-1]["state"], "done")
        self.assertTrue(any("ligne" in s["label"] and s["state"] == "done" for s in statuses))

        chart_event = next(e["data"] for e in events if e["event"] == "chart")
        self.assertEqual(chart_event["title"], "Les cinq pays les plus heureux en 2025")
        self.assertEqual(chart_event["id"], record["chart_id"])
        self.assertEqual(chart_event["csv_url"], f"/api/datasets/{record['dataset_id']}/csv")
        self.assertEqual(chart_event["figure"]["data"][0]["type"], "bar")
        self.assertEqual(chart_event["code"], VALID_CODE)
        self.assertEqual(chart_event["dataset_id"], record["dataset_id"])
        # The model sees the statistics printed by its chart code before writing the explanation.
        self.assertIn("Premier=Finlande|7.764", str(llm.requests[2][-1]["content"]))

        final = next(e["data"] for e in events if e["event"] == "final")
        self.assertEqual(final["chart_id"], record["chart_id"])
        self.assertIn("Finlande", final["content"])
        self.assertTrue(final["message_id"].startswith("m_"))

        # The persisted chart carries the title given to present_answer, not render_chart.
        stored_chart = store.get_chart(record["chart_id"])
        assert stored_chart is not None
        self.assertEqual(stored_chart["title"], "Les cinq pays les plus heureux en 2025")

        # Tool results went back to the model with the printed statistics.
        self.assertIn("statistiques_imprimees", json.dumps(llm.requests[2][-1], ensure_ascii=False))

        # Follow-up in the same session: history includes the internal chart context.
        events2 = collect(agent, session_id, "Et en 2024 ?")
        self.assertEqual(events2[0]["data"]["session_id"], session_id)
        self.assertEqual(events2[-1]["event"], "done")
        final2 = next(e["data"] for e in events2 if e["event"] == "final")
        self.assertIsNone(final2["chart_id"])

        sent = second_turn_view["messages"]
        self.assertEqual(sent[0]["role"], "system")
        roles = [m["role"] for m in sent[1:]]
        self.assertEqual(roles, ["user", "assistant", "tool", "assistant", "tool", "user"])
        replay = sent[2]["tool_calls"][0]["function"]["arguments"]
        self.assertIn(record["dataset_id"], replay)
        self.assertIn("px.bar", replay)
        self.assertFalse(any("px.bar" in (m.get("content") or "") for m in sent[1:]))
        self.assertEqual(sent[-1]["content"], "Et en 2024 ?")

    def test_previous_chart_cannot_be_presented_again(self) -> None:
        record: dict[str, Any] = {}
        tool_feedback: list[str] = []

        def reuse_old_chart(messages: list[dict[str, Any]], _tools: list[dict[str, Any]]) -> dict[str, Any]:
            return tool_call(
                "call_bad",
                "present_answer",
                {"chart_id": "ch_from_previous_turn", "titre": "Ancien graphique", "explication": "Ceci ne doit pas passer."},
            )

        def recover(messages: list[dict[str, Any]], _tools: list[dict[str, Any]]) -> dict[str, Any]:
            result = last_tool_result(messages)
            tool_feedback.append(str(result.get("erreur")))
            return {"role": "assistant", "content": "Je ne peux pas réafficher l'ancien graphique ; voici une réponse sans graphique."}

        llm = ScriptedLLM([*happy_path_steps(record), reuse_old_chart, recover])
        agent, store, _ = self.build_agent(llm)

        events = collect(agent, None, "Top 5 en 2025")
        session_id = events[0]["data"]["session_id"]
        self.assertTrue(any(e["event"] == "chart" for e in events))

        events2 = collect(agent, session_id, "Montre encore le même graphique")
        names = [e["event"] for e in events2]
        self.assertNotIn("chart", names)
        self.assertIn("final", names)
        final2 = next(e["data"] for e in events2 if e["event"] == "final")
        self.assertIsNone(final2["chart_id"])
        self.assertTrue(tool_feedback and "chart_id inconnu" in tool_feedback[0])

    def test_model_error_emits_french_error_once(self) -> None:
        class AuthError(Exception):
            status_code = 401

        class FailingLLM:
            async def complete(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> dict[str, Any]:
                raise AuthError("Incorrect API key provided")

        agent, store, _ = self.build_agent(FailingLLM())  # type: ignore[arg-type]
        events = collect(agent, None, "Bonjour, que montre le classement 2025 ?")
        names = [e["event"] for e in events]
        self.assertEqual(names.count("error"), 1)
        self.assertEqual(names[-1], "done")
        self.assertNotIn("final", names)
        error = next(e["data"] for e in events if e["event"] == "error")
        self.assertIn("clé API", error["message"])
        last_status = [e["data"] for e in events if e["event"] == "status"][-1]
        self.assertEqual(last_status["state"], "error")

        session = store.get_session(events[0]["data"]["session_id"])
        assert session is not None
        self.assertEqual([m["role"] for m in session["messages"]], ["user"])  # no assistant message persisted

    def test_unconfigured_model_is_reported_cleanly(self) -> None:
        settings = make_settings(self._tmp, openai_api_key="")
        settings.ensure_directories()
        data = HappinessData(DATA_PATH)
        agent = HappinessAgent(
            settings=settings,
            data=data,
            queries=QueryService(data, settings.datasets_dir),
            executor=ExecutorService(5),
            store=Store(settings.db_path),
        )
        events = collect(agent, None, "Quels sont les pays les plus heureux ?")
        error = next(e["data"] for e in events if e["event"] == "error")
        self.assertIn("n'est pas configuré", error["message"])
        self.assertEqual(events[-1]["event"], "done")

    def test_disconnect_cancels_turn_and_removes_orphan_question(self) -> None:
        class SlowLLM:
            async def complete(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> dict[str, Any]:
                await asyncio.sleep(30)
                return {"role": "assistant", "content": "Jamais renvoyé."}

        agent, store, _ = self.build_agent(SlowLLM())  # type: ignore[arg-type]

        async def run() -> tuple[str, list[str]]:
            chunks: list[str] = []
            stream = _sse_event_stream(
                agent.stream_turn(None, "Question abandonnée en plein appel modèle"),
                heartbeat_seconds=0.01,
            )

            async def consume() -> None:
                async for chunk in stream:
                    chunks.append(chunk)

            consumer = asyncio.create_task(consume())
            while not any(chunk.startswith("event: status") for chunk in chunks):
                await asyncio.sleep(0.005)
            # The question is persisted and the agent is now waiting on the slow model.
            await asyncio.sleep(0.06)
            consumer.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await consumer
            session_id = next(
                json.loads(chunk.split("data: ", 1)[1])["session_id"]
                for chunk in chunks
                if chunk.startswith("event: session")
            )
            return session_id, chunks

        session_id, chunks = asyncio.run(run())
        self.assertIn(SSE_HEARTBEAT, chunks, "des commentaires de maintien de connexion doivent partir pendant l'attente")
        self.assertFalse(any(chunk.startswith("event: final") for chunk in chunks))
        # The client is gone: the orphan user message is removed from the history.
        session = store.get_session(session_id)
        assert session is not None
        self.assertEqual(session["messages"], [])


LEAKED_REPLY = "[Contexte interne du tour précédent]\n```python\nfig = go.Figure()\n```"


class ReplyGuardTests(TempDirTestCase):
    build_agent = AgentTests.build_agent

    def test_code_written_as_text_is_retried_until_tools_are_used(self) -> None:
        record: dict[str, Any] = {}
        llm = ScriptedLLM([{"role": "assistant", "content": LEAKED_REPLY}, *happy_path_steps(record)])
        agent, _, _ = self.build_agent(llm)
        events = collect(agent, None, "Un radar pour la France")
        self.assertEqual([e["event"] for e in events][-3:], ["chart", "final", "done"])

    def test_rendered_chart_is_shown_without_present_answer(self) -> None:
        record: dict[str, Any] = {}
        text = {"role": "assistant", "content": LEAKED_REPLY}
        llm = ScriptedLLM([*happy_path_steps(record)[:2], text, text, text])
        agent, _, _ = self.build_agent(llm)
        events = collect(agent, None, "Top 5")
        self.assertEqual([e["event"] for e in events][-3:], ["chart", "final", "done"])
        self.assertNotIn("go.Figure", events[-2]["data"]["content"])

    def test_persistent_code_reply_is_never_displayed(self) -> None:
        llm = ScriptedLLM([{"role": "assistant", "content": LEAKED_REPLY}] * 3)
        agent, _, _ = self.build_agent(llm)
        events = collect(agent, None, "Un radar pour la France")
        names = [e["event"] for e in events]
        self.assertIn("error", names)
        self.assertNotIn("final", names)


class SseStreamTests(unittest.TestCase):
    def test_heartbeats_are_sent_during_silent_model_calls(self) -> None:
        async def slow_source():
            yield {"event": "session", "data": {"session_id": "s_test"}}
            await asyncio.sleep(0.22)
            yield {"event": "final", "data": {"message_id": "m_test", "content": "Terminé.", "chart_id": None}}
            yield {"event": "done", "data": {}}

        async def run() -> list[str]:
            return [chunk async for chunk in _sse_event_stream(slow_source(), heartbeat_seconds=0.05)]

        chunks = asyncio.run(run())
        self.assertEqual(chunks[0], 'event: session\ndata: {"session_id": "s_test"}\n\n')
        self.assertEqual(chunks[-1], "event: done\ndata: {}\n\n")
        pings = [index for index, chunk in enumerate(chunks) if chunk == SSE_HEARTBEAT]
        self.assertGreaterEqual(len(pings), 2)
        final_index = next(index for index, chunk in enumerate(chunks) if chunk.startswith("event: final"))
        self.assertLess(pings[0], final_index)
        # Heartbeats are SSE comments: no event line, so clients ignore them safely.
        self.assertTrue(SSE_HEARTBEAT.startswith(":"))
        self.assertNotIn("event:", SSE_HEARTBEAT)

    def test_heartbeat_can_be_disabled_and_source_errors_are_reported(self) -> None:
        async def broken_source():
            yield {"event": "session", "data": {"session_id": "s_test"}}
            raise RuntimeError("boom")

        async def run() -> list[str]:
            return [chunk async for chunk in _sse_event_stream(broken_source(), heartbeat_seconds=0)]

        chunks = asyncio.run(run())
        self.assertNotIn(SSE_HEARTBEAT, chunks)
        self.assertEqual(len(chunks), 3)
        self.assertTrue(chunks[0].startswith("event: session"))
        self.assertTrue(chunks[1].startswith("event: error"))
        self.assertIn("erreur inattendue", chunks[1])
        self.assertEqual(chunks[2], "event: done\ndata: {}\n\n")


def parse_sse(text: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    for block in text.split("\n\n"):
        name = ""
        data = ""
        for line in block.splitlines():
            if line.startswith("event:"):
                name = line[6:].strip()
            elif line.startswith("data:"):
                data += line[5:].strip()
        if name and data:
            events.append((name, json.loads(data)))
    return events


class ApiTests(TempDirTestCase):
    def test_http_flow(self) -> None:
        record: dict[str, Any] = {}
        llm = ScriptedLLM([*happy_path_steps(record), {"role": "assistant", "content": "Réponse de suivi."}])
        app = create_app(app_settings=make_settings(self._tmp), llm=llm)

        with TestClient(app) as client:
            health = client.get("/api/health")
            self.assertEqual(health.status_code, 200)
            self.assertTrue(health.json()["model_configured"])
            self.assertEqual(health.json()["dataset"], {"lignes": 1015, "pays": 155})

            overview = client.get("/api/overview").json()
            self.assertEqual(overview["top_pays"][0]["pays"], "Finlande")
            self.assertEqual(overview["service"], {"model_configured": True, "model": "fake-model"})

            validation = client.post("/api/chat", json={"session_id": None, "message": ""})
            self.assertEqual(validation.status_code, 422)

            response = client.post("/api/chat", json={"session_id": None, "message": "Top 5 pays 2025"})
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.headers["content-type"].startswith("text/event-stream"))
            events = parse_sse(response.text)
            names = [name for name, _ in events]
            self.assertEqual(names[0], "session")
            self.assertEqual(names[-3:], ["chart", "final", "done"])
            session_id = events[0][1]["session_id"]
            self.assertTrue(session_id.startswith("s_"))

            session = client.get(f"/api/sessions/{session_id}").json()
            self.assertEqual([m["role"] for m in session["messages"]], ["user", "assistant"])
            chart_payload = session["messages"][1]["chart"]
            self.assertEqual(chart_payload["id"], record["chart_id"])
            self.assertEqual(chart_payload["title"], "Les cinq pays les plus heureux en 2025")
            self.assertEqual(chart_payload["figure"]["data"][0]["type"], "bar")

            chart_response = client.get(f"/api/charts/{record['chart_id']}")
            self.assertEqual(chart_response.status_code, 200)
            self.assertEqual(chart_response.json()["dataset_id"], record["dataset_id"])

            csv_response = client.get(f"/api/datasets/{record['dataset_id']}/csv")
            self.assertEqual(csv_response.status_code, 200)
            self.assertIn("text/csv", csv_response.headers["content-type"])
            self.assertIn("attachment", csv_response.headers["content-disposition"])
            csv_text = csv_response.content.decode("utf-8-sig")
            self.assertEqual(len(csv_text.strip().splitlines()), 6)  # header + 5 countries
            self.assertIn("Finlande", csv_text)

            # Filtering an AI chart re-runs its code on a filtered copy of its dataset.
            filtered = client.post(
                f"/api/charts/{record['chart_id']}/filter", json={"pays": ["FIN", "ISL"]}
            )
            self.assertEqual(filtered.status_code, 200, filtered.text)
            filtered_payload = filtered.json()
            self.assertEqual(filtered_payload["nb_lignes"], 2)
            self.assertEqual(filtered_payload["nb_lignes_source"], 5)
            self.assertEqual(len(filtered_payload["figure"]["data"][0]["x"]), 2)
            self.assertEqual(filtered_payload["filtres"], {"pays": ["FIN", "ISL"]})

            empty_filter = client.post(
                f"/api/charts/{record['chart_id']}/filter", json={"pays": ["FRA"]}
            )
            self.assertEqual(empty_filter.status_code, 400)
            self.assertIn("Aucune ligne", empty_filter.json()["detail"])

            missing_column = client.post(
                f"/api/charts/{record['chart_id']}/filter", json={"regions": ["Europe de l'Ouest"]}
            )
            self.assertEqual(missing_column.status_code, 400)
            self.assertIn("region", missing_column.json()["detail"])

            self.assertEqual(
                client.post("/api/charts/ch_unknown/filter", json={"annees": [2025]}).status_code,
                404,
            )

            self.assertEqual(client.get("/api/sessions/s_unknown").status_code, 404)
            self.assertEqual(client.get("/api/charts/ch_unknown").status_code, 404)
            self.assertEqual(client.get("/api/datasets/ds_0000000000000000/csv").status_code, 404)

            # Follow-up uses the same session and keeps its history server-side.
            follow_up = client.post("/api/chat", json={"session_id": session_id, "message": "Et en 2024 ?"})
            events2 = parse_sse(follow_up.text)
            self.assertEqual(events2[0], ("session", {"session_id": session_id}))
            final2 = next(data for name, data in events2 if name == "final")
            self.assertEqual(final2["content"], "Réponse de suivi.")
            session2 = client.get(f"/api/sessions/{session_id}").json()
            self.assertEqual([m["role"] for m in session2["messages"]], ["user", "assistant", "user", "assistant"])

    def test_explorer_endpoint_returns_compact_dataset(self) -> None:
        app = create_app(app_settings=make_settings(self._tmp))
        with TestClient(app) as client:
            response = client.get("/api/explorer/data")
            self.assertEqual(response.status_code, 200)
            self.assertIn("max-age=300", response.headers.get("cache-control", ""))
            payload = response.json()
            self.assertEqual(len(payload["lignes"]), 1015)
            self.assertEqual(len(payload["pays"]), 155)
            self.assertEqual(payload["meta"]["derniere_annee"], 2025)
            self.assertEqual(len(payload["lignes"][0]), len(payload["meta"]["colonnes"]))
            self.assertEqual(payload["pays"][0]["nom"], "Afghanistan")

    def test_missing_model_key_is_exposed_in_overview(self) -> None:
        app = create_app(app_settings=make_settings(self._tmp, openai_api_key=""))
        with TestClient(app) as client:
            overview = client.get("/api/overview").json()
            self.assertFalse(overview["service"]["model_configured"])
            response = client.post("/api/chat", json={"session_id": None, "message": "Bonjour"})
            events = parse_sse(response.text)
            error = next(data for name, data in events if name == "error")
            self.assertIn("n'est pas configuré", error["message"])


if __name__ == "__main__":
    unittest.main()
