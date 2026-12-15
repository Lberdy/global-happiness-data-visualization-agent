from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

WORKER_PATH = Path(__file__).resolve().parent / "executor_worker.py"


class ExecutorService:
    """Runs generated Plotly code in a separate, restricted Python process.

    The worker receives a dataset CSV path and the code, loads the data itself, and
    returns validated Plotly figure JSON. Generated code never touches files, the
    network, environment secrets or the web server process.

    Local development uses an isolated subprocess with AST validation and restricted
    builtins. For public deployments, run the same worker in a no-network container
    with CPU/memory limits (see README).
    """

    def __init__(self, timeout_seconds: float = 20.0, worker_path: Path | None = None):
        self.timeout_seconds = timeout_seconds
        self.worker_path = worker_path or WORKER_PATH

    def run(self, csv_path: Path, code: str) -> dict[str, Any]:
        payload = json.dumps({"csv_path": str(Path(csv_path).resolve()), "code": code}, ensure_ascii=False)

        with tempfile.TemporaryDirectory(prefix="lindice-exec-") as workdir:
            env = self._minimal_env(workdir)
            kwargs: dict[str, Any] = {}
            if os.name == "nt":
                kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)

            try:
                completed = subprocess.run(
                    [sys.executable, "-I", "-X", "utf8", str(self.worker_path)],
                    input=payload.encode("utf-8"),
                    capture_output=True,
                    timeout=self.timeout_seconds,
                    cwd=workdir,
                    env=env,
                    **kwargs,
                )
            except subprocess.TimeoutExpired:
                return {
                    "ok": False,
                    "error_type": "Timeout",
                    "error": (
                        f"Le code du graphique a dépassé le délai de {self.timeout_seconds:.0f} s et a été interrompu. "
                        "Simplifiez le code ou réduisez le volume de données."
                    ),
                }
            except OSError as exc:
                return {
                    "ok": False,
                    "error_type": "ExecutorUnavailable",
                    "error": f"L'exécuteur de graphiques n'a pas pu démarrer : {exc}",
                }

        raw = completed.stdout.decode("utf-8", errors="replace").strip()
        try:
            result = json.loads(raw)
        except Exception:
            stderr = completed.stderr.decode("utf-8", errors="replace")[-1200:]
            return {
                "ok": False,
                "error_type": "ExecutorProtocolError",
                "error": "L'exécuteur a renvoyé une réponse illisible.",
                "details": stderr,
            }
        if not isinstance(result, dict) or "ok" not in result:
            return {
                "ok": False,
                "error_type": "ExecutorProtocolError",
                "error": "L'exécuteur a renvoyé une réponse inattendue.",
            }
        return result

    @staticmethod
    def _minimal_env(workdir: str) -> dict[str, str]:
        # Whitelist of environment variables: no API keys, tokens or app secrets.
        env = {
            "PYTHONUTF8": "1",
            "PYTHONIOENCODING": "utf-8",
            "PYTHONDONTWRITEBYTECODE": "1",
            "TEMP": workdir,
            "TMP": workdir,
            "TMPDIR": workdir,
            "HOME": workdir,
            "USERPROFILE": workdir,
        }
        for key in ("SYSTEMROOT", "WINDIR", "PATH", "COMSPEC"):
            if key in os.environ:
                env[key] = os.environ[key]
        return env
