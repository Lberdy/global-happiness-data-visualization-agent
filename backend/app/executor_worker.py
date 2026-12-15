"""Isolated worker that runs model-generated Plotly code and returns figure JSON.

This file is executed as a standalone script (``python -I executor_worker.py``) so it
must only depend on the standard library, pandas and plotly. The parent process
sends a JSON request on stdin: {"csv_path": ..., "code": ...}. The worker loads the
dataset itself, so generated code never reads files: it only receives ``df``.
"""

from __future__ import annotations

import ast
import builtins
import contextlib
import io
import json
import re
import sys
import time
import traceback
from typing import Any

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import plotly.io as pio
from plotly.basedatatypes import BaseFigure

MAX_CODE_CHARS = 20_000
MAX_STDOUT_CHARS = 8_000
MAX_FIGURE_CHARS = 1_500_000
MAX_POINTS = 6_000
MAX_TRACES = 30
TAILWIND_CHARTS = {
    "scatter",
    "scattergl",
    "bar",
    "line",
    "box",
    "violin",
    "histogram",
    "histogram2d",
    "histogram2dcontour",
    "area",
    "barpolar",
    "scatterpolar",
    "scatterpolargl",
    "scatterternary",
    "candlestick",
    "ohlc",
    "waterfall",
    "funnel",
    "funnelarea",
    "splom",
    "densitymapbox",
}

INK = "#14352E"
INK_SOFT = "#4B655D"
LINE = "#DCE5DC"
PAPER = "#FBFCF8"
SUN = "#F2B33D"
PALETTE = [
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
]

ALLOWED_MODULES = {
    "pandas",
    "numpy",
    "plotly",
    "plotly.express",
    "plotly.graph_objects",
    "plotly.subplots",
    "plotly.colors",
    "math",
    "statistics",
    "json",
    "textwrap",
    "datetime",
}
ALLOWED_FROM_PLOTLY = {"express", "graph_objects", "subplots", "colors"}

BLOCKED_CALL_NAMES = {
    "open",
    "eval",
    "exec",
    "compile",
    "__import__",
    "input",
    "breakpoint",
    "globals",
    "locals",
    "vars",
    "dir",
    "getattr",
    "setattr",
    "delattr",
    "help",
    "exit",
    "quit",
    "memoryview",
    "super",
    "object",
    "type",
}

BLOCKED_METHODS = {
    "eval",
    "query",
    "to_csv",
    "to_pickle",
    "to_excel",
    "to_parquet",
    "to_feather",
    "to_hdf",
    "to_sql",
    "to_clipboard",
    "to_json",
    "to_html",
    "to_latex",
    "to_markdown",
    "to_string",
    "to_xml",
    "to_orc",
    "to_stata",
    "to_gbq",
    "write_html",
    "write_image",
    "write_json",
    "write",
    "writelines",
    "savefig",
    "show",
    "system",
    "popen",
    "spawn",
    "fork",
    "remove",
    "unlink",
    "rmdir",
    "mkdir",
    "makedirs",
    "chdir",
    "startfile",
    "kill",
    "save",
    "savetxt",
    "savez",
    "savez_compressed",
    "tofile",
    "fromfile",
    "loadtxt",
    "memmap",
}

SAFE_BUILTIN_NAMES = [
    "abs",
    "all",
    "any",
    "bool",
    "dict",
    "divmod",
    "enumerate",
    "filter",
    "float",
    "format",
    "frozenset",
    "int",
    "isinstance",
    "issubclass",
    "iter",
    "len",
    "list",
    "map",
    "max",
    "min",
    "next",
    "pow",
    "print",
    "range",
    "repr",
    "reversed",
    "round",
    "set",
    "slice",
    "sorted",
    "str",
    "sum",
    "tuple",
    "zip",
    "Exception",
    "ValueError",
    "TypeError",
    "KeyError",
    "IndexError",
    "ZeroDivisionError",
    "RuntimeError",
]


class CodeRejected(Exception):
    """Raised when generated code violates the execution policy."""


def _is_allowed_module(name: str) -> bool:
    if name in ALLOWED_MODULES and name != "plotly":
        return True
    return False


def _safe_import(name: str, globals_: Any = None, locals_: Any = None, fromlist: Any = (), level: int = 0) -> Any:
    if level != 0:
        raise ImportError("Les imports relatifs ne sont pas autorisés.")
    if not _is_allowed_module(name):
        raise ImportError(f"Import non autorisé : {name}")
    return builtins.__import__(name, globals_, locals_, fromlist, level)


SAFE_BUILTINS: dict[str, Any] = {
    name: getattr(builtins, name) for name in SAFE_BUILTIN_NAMES if hasattr(builtins, name)
}
SAFE_BUILTINS["__import__"] = _safe_import


class PolicyValidator(ast.NodeVisitor):
    def fail(self, node: ast.AST, message: str) -> None:
        lineno = getattr(node, "lineno", "?")
        raise CodeRejected(f"ligne {lineno} : {message}")

    # -- imports ---------------------------------------------------------------
    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            if not _is_allowed_module(alias.name):
                self.fail(node, f"import non autorisé « {alias.name} »")
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        module = node.module or ""
        if node.level:
            self.fail(node, "import relatif interdit")
        if module == "plotly":
            for alias in node.names:
                if alias.name not in ALLOWED_FROM_PLOTLY:
                    self.fail(node, f"import non autorisé « plotly.{alias.name} »")
        elif not _is_allowed_module(module):
            self.fail(node, f"import non autorisé « {module} »")
        for alias in node.names:
            if alias.name == "*":
                self.fail(node, "import avec * interdit")
        self.generic_visit(node)

    # -- names & attributes ------------------------------------------------------
    def visit_Name(self, node: ast.Name) -> None:
        if node.id.startswith("_"):
            self.fail(node, f"nom réservé « {node.id} »")
        self.generic_visit(node)

    def visit_Attribute(self, node: ast.Attribute) -> None:
        if node.attr.startswith("_"):
            self.fail(node, f"attribut réservé « {node.attr} »")
        if node.attr in {"environ", "getenv", "putenv"}:
            self.fail(node, f"accès interdit « {node.attr} »")
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        func = node.func
        if isinstance(func, ast.Name) and func.id in BLOCKED_CALL_NAMES:
            self.fail(node, f"appel interdit « {func.id} »")
        if isinstance(func, ast.Name) and func.id.startswith("_"):
            self.fail(node, "appel de fonction réservé")
        if isinstance(func, ast.Attribute):
            if func.attr in BLOCKED_METHODS or func.attr.startswith(("write_", "read_", "read_csv", "read_json", "read_pickle", "read_parquet")):
                self.fail(node, f"méthode interdite « {func.attr} »")
        self.generic_visit(node)


def validate_code(code: str) -> None:
    if not isinstance(code, str) or not code.strip():
        raise CodeRejected("Le code est vide.")
    if len(code) > MAX_CODE_CHARS:
        raise CodeRejected(f"Le code dépasse la limite de {MAX_CODE_CHARS} caractères.")
    try:
        tree = ast.parse(code, filename="<graphique>", mode="exec")
    except SyntaxError as exc:
        raise CodeRejected(f"Erreur de syntaxe ligne {exc.lineno} : {exc.msg}") from exc
    PolicyValidator().visit(tree)


def register_template() -> None:
    template = go.layout.Template()
    template.layout = go.Layout(
        font=dict(family="'Instrument Sans', 'Segoe UI', sans-serif", color=INK, size=13),
        title=dict(
            font=dict(
                family="'Bricolage Grotesque', 'Instrument Sans', 'Segoe UI', sans-serif",
                size=20,
                color=INK,
            ),
            x=0,
            xanchor="left",
        ),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        colorway=PALETTE,
        margin=dict(l=68, r=28, t=44, b=58),
        height=460,
        xaxis=dict(
            gridcolor="#E4EAE2",
            linecolor="#B9C9BF",
            zeroline=False,
            automargin=True,
            tickfont=dict(size=12, color=INK_SOFT),
            title=dict(font=dict(size=13, color=INK_SOFT), standoff=10),
        ),
        yaxis=dict(
            gridcolor="#E4EAE2",
            linecolor="#B9C9BF",
            zeroline=False,
            automargin=True,
            tickfont=dict(size=12, color=INK_SOFT),
            title=dict(font=dict(size=13, color=INK_SOFT), standoff=10),
        ),
        legend=dict(
            orientation="h",
            yanchor="bottom",
            y=1.02,
            xanchor="left",
            x=0,
            font=dict(size=12, color=INK_SOFT),
            bgcolor="rgba(0,0,0,0)",
            title=dict(text=""),
        ),
        hoverlabel=dict(
            bgcolor=INK,
            bordercolor=INK,
            font=dict(color="#F7F8F3", family="'Instrument Sans', 'Segoe UI', sans-serif", size=12),
        ),
        geo=dict(
            bgcolor="rgba(0,0,0,0)",
            showframe=False,
            showcountries=True,
            countrycolor="#D5DED6",
            coastlinecolor="#D5DED6",
            showland=True,
            landcolor="#EEF1E7",
            showlakes=False,
            projection=dict(type="natural earth"),
        ),
    )
    pio.templates["lindice"] = template
    pio.templates.default = "lindice"
    px.defaults.template = "lindice"
    px.defaults.color_discrete_sequence = PALETTE
    px.defaults.color_continuous_scale = [
        [0.0, "#EEF1E7"],
        [0.35, "#BFD8B8"],
        [0.65, SUN],
        [1.0, "#1F6F5C"],
    ]


def _count_points(traces: list[dict[str, Any]]) -> int:
    total = 0
    for trace in traces:
        total += len(trace.get("x", []) or [])
        total += len(trace.get("y", []) or [])
        total += len(trace.get("labels", []) or [])
        total += len(trace.get("values", []) or [])
        total += len(trace.get("locations", []) or [])
    return total


def _has_axis_titles(layout: dict[str, Any]) -> tuple[bool, bool]:
    xaxis = layout.get("xaxis") or {}
    yaxis = layout.get("yaxis") or {}
    x_title = (xaxis.get("title") or {}).get("text")
    y_title = (yaxis.get("title") or {}).get("text")
    return bool(x_title and str(x_title).strip()), bool(y_title and str(y_title).strip())


def _warnings_for(figure: dict[str, Any]) -> list[str]:
    warnings: list[str] = []
    traces = figure.get("data") or []
    layout = figure.get("layout") or {}
    types = {str(t.get("type", "scatter")) for t in traces}
    if types & TAILWIND_CHARTS:
        has_x, has_y = _has_axis_titles(layout)
        if not has_x:
            warnings.append("Titre de l'axe des abscisses manquant : ajoutez fig.update_xaxes(title_text='…') en français.")
        if not has_y:
            warnings.append("Titre de l'axe des ordonnées manquant : ajoutez fig.update_yaxes(title_text='…') en français.")
    if len(traces) > MAX_TRACES:
        warnings.append(
            f"{len(traces)} traces : le graphique risque d'être surchargé. Limitez le nombre de séries ou utilisez la couleur/les facettes."
        )
    points = _count_points(traces)
    if points > MAX_POINTS:
        warnings.append(f"Environ {points} points tracés : trop de données pour une lecture claire. Filtrez ou agrégéz.")
    if len(traces) > 8 and types & {"scatter", "scattergl", "line"} and "color" not in layout:
        warnings.append(
            "Beaucoup de séries : si le graphique est un nuage de points, colorez par région avec color=region pour éviter la surcharge."
        )
    return warnings


def run(payload: dict[str, Any]) -> dict[str, Any]:
    started = time.perf_counter()
    code = payload.get("code", "")
    csv_path = payload.get("csv_path", "")

    try:
        validate_code(code)
    except CodeRejected as exc:
        return {
            "ok": False,
            "error_type": "CodeRejected",
            "error": f"Code refusé par le validateur : {exc}",
            "duration_ms": int((time.perf_counter() - started) * 1000),
        }

    try:
        df = pd.read_csv(csv_path, encoding="utf-8-sig")
    except Exception as exc:  # pragma: no cover - infrastructure failure
        return {
            "ok": False,
            "error_type": "DatasetError",
            "error": f"Impossible de charger le jeu de données : {exc}",
            "duration_ms": int((time.perf_counter() - started) * 1000),
        }

    register_template()
    namespace: dict[str, Any] = {"__builtins__": SAFE_BUILTINS, "df": df, "__name__": "graphique"}
    captured = io.StringIO()
    try:
        compiled = compile(code, "<graphique>", "exec")
        with contextlib.redirect_stdout(captured):
            exec(compiled, namespace, namespace)  # noqa: S102 - sandboxed worker, see validate_code
    except Exception as exc:
        captured_text = captured.getvalue()[:MAX_STDOUT_CHARS]
        return {
            "ok": False,
            "error_type": type(exc).__name__,
            "error": f"{type(exc).__name__}: {exc}",
            "traceback": _short_traceback(exc),
            "stdout": captured_text,
            "duration_ms": int((time.perf_counter() - started) * 1000),
        }

    fig = namespace.get("fig")
    if not isinstance(fig, BaseFigure):
        return {
            "ok": False,
            "error_type": "MissingFigure",
            "error": "La variable `fig` doit contenir une figure Plotly (plotly.graph_objects.Figure ou figure Plotly Express).",
            "stdout": captured.getvalue()[:MAX_STDOUT_CHARS],
            "duration_ms": int((time.perf_counter() - started) * 1000),
        }

    try:
        # Enforce the house theme even if the generated code set another template.
        fig.update_layout(template="lindice")
        figure_json = fig.to_json()
    except Exception as exc:
        return {
            "ok": False,
            "error_type": type(exc).__name__,
            "error": f"La figure n'a pas pu être sérialisée : {exc}",
            "traceback": _short_traceback(exc),
            "stdout": captured.getvalue()[:MAX_STDOUT_CHARS],
            "duration_ms": int((time.perf_counter() - started) * 1000),
        }

    if len(figure_json) > MAX_FIGURE_CHARS:
        return {
            "ok": False,
            "error_type": "FigureTooLarge",
            "error": f"La figure dépasse la limite de {MAX_FIGURE_CHARS // 1000} Ko. Réduisez le nombre de points ou de traces.",
            "stdout": captured.getvalue()[:MAX_STDOUT_CHARS],
            "duration_ms": int((time.perf_counter() - started) * 1000),
        }

    if re.search(r"https?://|javascript:|<script", figure_json, flags=re.IGNORECASE):
        return {
            "ok": False,
            "error_type": "ExternalContent",
            "error": "La figure contient une URL externe ou du contenu non autorisé. Utilisez uniquement les données fournies.",
            "stdout": captured.getvalue()[:MAX_STDOUT_CHARS],
            "duration_ms": int((time.perf_counter() - started) * 1000),
        }

    try:
        figure = json.loads(figure_json)
    except Exception as exc:
        return {
            "ok": False,
            "error_type": "SerializationError",
            "error": f"Figure JSON invalide : {exc}",
            "duration_ms": int((time.perf_counter() - started) * 1000),
        }

    if not isinstance(figure.get("data"), list) or not figure["data"]:
        return {
            "ok": False,
            "error_type": "EmptyFigure",
            "error": "La figure ne contient aucune trace. Ajoutez au moins un graphique à `fig`.",
            "stdout": captured.getvalue()[:MAX_STDOUT_CHARS],
            "duration_ms": int((time.perf_counter() - started) * 1000),
        }
    if not isinstance(figure.get("layout"), dict):
        return {
            "ok": False,
            "error_type": "InvalidFigure",
            "error": "La figure ne contient pas de layout valide.",
            "duration_ms": int((time.perf_counter() - started) * 1000),
        }
    if figure["layout"].get("images"):
        return {
            "ok": False,
            "error_type": "ExternalContent",
            "error": "Les images intégrées dans la figure ne sont pas autorisées.",
            "duration_ms": int((time.perf_counter() - started) * 1000),
        }

    stdout_text = captured.getvalue()
    if len(stdout_text) > MAX_STDOUT_CHARS:
        stdout_text = stdout_text[:MAX_STDOUT_CHARS] + "\n[sortie tronquée]"

    return {
        "ok": True,
        "figure": figure,
        "stdout": stdout_text,
        "warnings": _warnings_for(figure),
        "duration_ms": int((time.perf_counter() - started) * 1000),
    }


def _short_traceback(exc: BaseException) -> str:
    frames = traceback.extract_tb(exc.__traceback__)
    relevant = [f for f in frames if f.filename == "<graphique>"]
    if not relevant:
        relevant = frames[-3:]
    lines = ["Traceback (extrait) :"]
    for frame in relevant[-6:]:
        lines.append(f'  ligne {frame.lineno}, dans {frame.name or "<module>"}: {frame.line or ""}'.rstrip())
    lines.append(f"{type(exc).__name__}: {exc}")
    return "\n".join(lines)


def main() -> None:
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
        except Exception:
            pass
    try:
        payload = json.load(sys.stdin)
    except Exception as exc:  # pragma: no cover
        print(json.dumps({"ok": False, "error": f"Requête invalide : {exc}"}))
        return
    result = run(payload)
    sys.stdout.write(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
