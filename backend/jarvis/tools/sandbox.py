"""Ejecución aislada con Seatbelt (el mecanismo de sandbox del propio macOS).

Un proceso lanzado aquí: no tiene red, solo escribe en su espacio de trabajo, no puede leer tu carpeta
personal ni la base de datos de JARVIS, solo ejecuta binarios de una lista cerrada y tiene límites de
CPU, memoria, tamaño de archivo, número de procesos y tiempo.
"""

from __future__ import annotations

import asyncio
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

import psutil

from ..core.config import Config
from ..core.errors import Denied, Invalid, Unavailable
from .workspace import service_folder

SANDBOX_EXEC = "/usr/bin/sandbox-exec"
DEVELOPER = "/Library/Developer/CommandLineTools"
MAX_OUTPUT = 200_000
MAX_MEMORY = 2 * 1024**3
MAX_PROCESSES = 48
SPARE_PROCESSES = 150  # tope que impone el propio sistema mientras el vigilante reacciona

KIT_FOLDER = Path(__file__).parent / "kit"  # módulos propios que pueden importar los programas aislados
WEB_TEST = (
    "Aquí no hay red y un servidor no puede arrancar. Pruébalo sin arrancarlo: «from probar_web import pedir», "
    '«r = pedir(TuManejador, "POST", "/api/tareas", {"titulo": "x"})» y mira r.status y r.json()'
)
KIT = "la biblioteca estándar (para una web, http.server y sqlite3), numpy, pandas, matplotlib, openpyxl y pytest"

_COREUTILS = ("ls", "cat", "head", "tail", "wc", "grep", "find", "sort", "uniq", "diff", "cut", "stat", "du")
_GIT_READ = {"status", "diff", "log", "show", "blame", "ls-files", "shortlog", "rev-parse", "grep", "describe"}
# Nada pasa por un terminal, así que un «;» entre comillas es solo texto del programa. Entre comillas dobles, un terminal
# sí cambiaría `…` y $(…): quien lo escribe espera un resultado que aquí no llegaría.
_QUOTED = re.compile(r"""'[^']*'|"((?:\\.|[^"\\])*)\"""", re.S)
_CHAINED = re.compile(r"[|;&<>`\n]|\$\(")
_FIND_FORBIDDEN = {"-exec", "-execdir", "-ok", "-okdir", "-delete", "-fprint", "-fprintf", "-fls"}

PROFILE = """
(version 1)
(deny default)
(allow process-fork)
(allow signal (target same-sandbox))
; «deny default» no alcanza a estas operaciones: hay que nombrarlas. Sin ellas, un programa aislado puede leer los
; argumentos y las variables de entorno de tus otros programas, donde a veces hay claves, y el número de serie del Mac.
(deny process-info* iokit-get-properties nvram*)
(allow process-info* (target same-sandbox))
(allow sysctl-read
  (sysctl-name-prefix "hw.") (sysctl-name-prefix "kern.os") (sysctl-name "kern.version") (sysctl-name "kern.hostname")
  (sysctl-name "kern.argmax") (sysctl-name "kern.maxproc") (sysctl-name "kern.maxfilesperproc") (sysctl-name "kern.ngroups")
  (sysctl-name "kern.boottime") (sysctl-name "kern.usrstack64") (sysctl-name "kern.secure_kernel")
  (sysctl-name "kern.iossupportversion") (sysctl-name "sysctl.proc_cputype") (sysctl-name "vm.loadavg"))
; Sin esto, un proceso podría salirse de su grupo y seguir vivo después de detener el programa.
(deny syscall-unix (syscall-number SYS_setsid SYS_setpgid))
(allow ipc-posix-sem)
(allow mach-lookup
  (global-name "com.apple.system.opendirectoryd.libinfo")
  (global-name "com.apple.system.logger"))
(allow file-read-metadata)
(allow file-read* (literal "/"))
(allow file-read*
  (subpath "/usr/lib") (subpath "/usr/share") (subpath "/System/Library") (subpath "/System/Cryptexes")
  (subpath "/System/Volumes/Preboot/Cryptexes") (subpath "/private/var/db/timezone") (subpath "/private/var/db/dyld")
  (subpath "/Library/Apple/System/Library") (literal "/private/etc/localtime") (literal "/private/etc/apache2/mime.types")
  (literal "/dev/null") (literal "/dev/zero") (literal "/dev/random") (literal "/dev/urandom") (subpath "/dev/fd"))
(allow file-write-data (literal "/dev/null") (subpath "/dev/fd"))
{exec_rules}
{read_rules}
(deny file-read* (subpath (param "PRIVATE")) (regex #"/\\.env(\\.[^/]+)?$")
  (regex #"/\\.(ssh|aws|gnupg|netrc|npmrc|pypirc|git-credentials)(/|$)") (regex #"/([Kk]eychains|credentials|credentials\\.json)(/|$)")
  (regex #"/id_(rsa|dsa|ecdsa|ed25519)$") (regex #"\\.(pem|key|p12|pfx|keychain|keychain-db)$"))
(allow file-read* file-write* (subpath (param "WORKSPACE")))
(deny network*)
"""


@dataclass
class SandboxResult:
    exit_code: int
    stdout: str
    stderr: str
    duration_ms: int
    stopped: str = ""

    @property
    def ok(self) -> bool:
        return self.exit_code == 0 and not self.stopped

    def report(self) -> str:
        lines = [f"Código de salida: {self.exit_code}" + (f" ({self.stopped})" if self.stopped else "")]
        if self.stdout.strip():
            lines.append(f"Salida:\n{self.stdout.strip()}")
        if self.stderr.strip():
            lines.append(f"Errores:\n{self.stderr.strip()}")
        if len(lines) == 1:
            lines.append("(sin salida)")
        return "\n".join(lines)


class Sandbox:
    def __init__(self, config: Config):
        self._config = config
        self.python = config.sandbox_env / "bin" / "python"
        node = shutil.which("node")
        self.node = Path(node).resolve() if node else None

    def absent(self, modules: Iterable[str]) -> list[str]:
        """Los módulos que ni trae Python ni están en el entorno aislado."""
        folder = next((self.python.parent.parent / "lib").glob("python*/site-packages"), None)
        if folder is None:
            return []
        there = {p.name.split(".")[0] for p in (*folder.iterdir(), *KIT_FOLDER.iterdir())} | sys.stdlib_module_names
        return sorted({m.split(".")[0] for m in modules} - there)

    def status(self) -> dict[str, object]:
        problems = []
        if not os.path.exists(SANDBOX_EXEC):
            problems.append("macOS no ofrece sandbox-exec: la ejecución de código queda desactivada")
        if not self.python.exists():
            problems.append("Falta el entorno de Python aislado (ejecuta ./jarvis setup)")
        return {"ok": not problems, "problems": problems, "python": self.python.exists(), "node": self.node is not None}

    # ── Lista cerrada de comandos ────────────────────────────────────
    def parse(self, command: str) -> list[str]:
        bare = _QUOTED.sub(lambda m: "".join(re.findall(r"`|\$\(", m[1] or "")), command.strip())
        if _CHAINED.search(bare):
            raise Invalid(
                "Escribe un solo comando, sin tuberías, redirecciones ni encadenados (| ; & < > ` $()). "
                "Para varios pasos, escribe un programa y ejecútalo con code_run"
            )
        try:
            argv = shlex.split(command)
        except ValueError as error:
            raise Invalid(f"Comando mal escrito: {error}") from None
        if not argv:
            raise Invalid("El comando está vacío")
        name, args = argv[0], argv[1:]
        if name in ("python", "python3"):
            return [str(self.python), *args]
        if name == "pytest":
            return [str(self.python), "-m", "pytest", "-q", "-p", "no:cacheprovider", *args]
        if name == "node" and self.node:
            return [str(self.node), *args]
        if name == "git":
            if not args or args[0] not in _GIT_READ:
                raise Denied(f"De git solo se permiten consultas: {', '.join(sorted(_GIT_READ))}")
            return [f"{DEVELOPER}/usr/bin/git", "--no-pager", "-c", "core.fsmonitor=false", *args]
        if name in _COREUTILS:
            if name == "find" and _FIND_FORBIDDEN & set(args):
                raise Denied("find no puede ejecutar comandos ni borrar")
            return [next(p for p in (f"/bin/{name}", f"/usr/bin/{name}") if os.path.exists(p)), *args]
        allowed = ", ".join(("python", "pytest", "node", "git", *_COREUTILS))
        raise Denied(f"«{name}» no está en la lista de comandos permitidos: {allowed}", code="command_not_allowed")

    # ── Ejecución ────────────────────────────────────────────────────
    def _profile(self, workspace: Path, read_folders: list[Path]) -> tuple[str, dict[str, str]]:
        """Las rutas viajan como parámetros del perfil, nunca incrustadas en su texto."""
        params = {"WORKSPACE": str(workspace.resolve()), "PRIVATE": str(self._config.data_dir.resolve())}
        read: list[str] = []
        execute: list[str] = []

        def rule(bucket: list[str], path: Path | str, kind: str = "subpath") -> None:
            key = f"P{len(params)}"
            params[key] = os.path.realpath(path)
            bucket.append(f'({kind} (param "{key}"))')

        environment = self._config.sandbox_env
        interpreter = Path(os.path.realpath(self.python)).parents[1] if self.python.exists() else environment
        for path in (environment, interpreter):
            rule(read, path)
            rule(execute, path)
        # El enlace simbólico del entorno también debe poder recorrerse tal cual.
        rule(read, self._config.runtime_dir / "python")
        rule(read, KIT_FOLDER)
        rule(execute, self._config.runtime_dir / "python")
        for name in _COREUTILS:
            for folder in ("/bin", "/usr/bin"):
                if os.path.exists(f"{folder}/{name}"):
                    rule(execute, f"{folder}/{name}", "literal")
                    rule(read, f"{folder}/{name}", "literal")
        if os.path.exists(f"{DEVELOPER}/usr/bin/git"):
            rule(execute, f"{DEVELOPER}/usr/bin/git", "literal")
            rule(execute, f"{DEVELOPER}/usr/libexec/git-core")
            rule(read, DEVELOPER)
        if self.node:
            rule(execute, self.node, "literal")
            rule(read, self.node, "literal")
        for shared in read_folders:
            rule(read, shared)
        exec_rules = f"(allow process-exec {' '.join(execute)})"
        read_rules = f"(allow file-read* {' '.join(read)})"
        return PROFILE.format(exec_rules=exec_rules, read_rules=read_rules), params

    def _environment(self, scratch: Path) -> dict[str, str]:
        """Entorno mínimo y propio: no hereda variables, así que no puede filtrar claves."""
        return {
            "PATH": f"{self._config.sandbox_env / 'bin'}:/usr/bin:/bin",
            "HOME": str(scratch),
            "TMPDIR": str(scratch),
            "LANG": "es_ES.UTF-8",
            "LC_ALL": "es_ES.UTF-8",
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONUNBUFFERED": "1",
            "PYTHONNOUSERSITE": "1",
            "PYTHONUTF8": "1",
            "PYTHONPATH": str(KIT_FOLDER),
            "PYTEST_ADDOPTS": "-p comprobar_web --disable-warnings",
            "MPLBACKEND": "Agg",
            "MPLCONFIGDIR": str(scratch / "mpl"),
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_TERMINAL_PROMPT": "0",
            "NO_COLOR": "1",
        }

    async def run(
        self,
        argv: list[str],
        workspace: Path,
        *,
        timeout_s: float = 60,
        read_folders: list[Path] | None = None,
        cwd: Path | None = None,
    ) -> SandboxResult:
        if not os.path.exists(SANDBOX_EXEC) or not self.python.exists():
            raise Unavailable("El entorno aislado no está disponible: ejecuta «./jarvis setup»", code="sandbox_missing")
        workspace = workspace.resolve()
        scratch = service_folder(workspace, ".tmp")
        profile, params = self._profile(workspace, read_folders or [])
        definitions = [part for key, value in params.items() for part in ("-D", f"{key}={value}")]
        limits = 'ulimit -c 0; ulimit -t "$1"; ulimit -f "$2"; ulimit -u "$3"; ulimit -n 256; shift 3; exec "$@"'
        full = [
            "/bin/sh",
            "-c",
            limits,
            "jarvis-sandbox",
            str(int(timeout_s) + 5),
            str(256 * 1024 * 2),  # 256 MB
            str(len(psutil.pids()) + SPARE_PROCESSES),
            SANDBOX_EXEC,
            "-p",
            profile,
            *definitions,
            *argv,
        ]
        started = time.perf_counter()
        process = await asyncio.create_subprocess_exec(
            *full,
            cwd=cwd or workspace,
            env=self._environment(scratch),
            stdin=subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            start_new_session=True,
        )
        assert process.stdout and process.stderr
        stopped = ""
        kept: tuple[list[bytes], list[bytes]] = ([], [])
        readers = [asyncio.create_task(self._drain(s, k)) for s, k in zip((process.stdout, process.stderr), kept, strict=True)]
        guard = asyncio.create_task(self._guard(process.pid))
        waiter = asyncio.create_task(process.wait())
        try:
            done, _ = await asyncio.wait({guard, waiter}, timeout=timeout_s, return_when=asyncio.FIRST_COMPLETED)
            if waiter not in done:
                stopped = guard.result() if guard in done else f"detenido al superar {timeout_s:.0f} s"
                self._kill(process.pid)
            await waiter
            self._kill(process.pid)  # hijos que hayan quedado sueltos: comparten grupo y no pueden salirse de él
            _, open_pipes = await asyncio.wait(readers, timeout=5)
            for reader in open_pipes:
                reader.cancel()
        except BaseException:
            self._kill(process.pid)
            for task in (*readers, waiter):
                task.cancel()
            raise
        finally:
            guard.cancel()
        return SandboxResult(
            exit_code=process.returncode if process.returncode is not None else -1,
            stdout=self._text(kept[0]),
            stderr=self._text(kept[1]),
            stopped=stopped,
            duration_ms=int((time.perf_counter() - started) * 1000),
        )

    @staticmethod
    async def _drain(stream: asyncio.StreamReader, kept: list[bytes]) -> None:
        """Lee hasta el final aunque solo se guarde el principio: si no, el programa se quedaría esperando."""
        size = 0
        while chunk := await stream.read(65536):
            if size < MAX_OUTPUT:
                kept.append(chunk[: MAX_OUTPUT - size])
            size += len(chunk)
        if size > MAX_OUTPUT:
            kept.append(f"\n[… salida recortada: {size} bytes en total …]".encode())

    @staticmethod
    def _text(kept: list[bytes]) -> str:
        return b"".join(kept).decode("utf-8", errors="replace")

    @staticmethod
    def _family(group: int) -> list[int]:
        """Todos los procesos del grupo, también los que su padre haya dejado huérfanos."""
        members = []
        for pid in psutil.pids():
            try:
                if os.getpgid(pid) == group:
                    members.append(pid)
            except (ProcessLookupError, PermissionError):
                continue
        return members

    @classmethod
    async def _guard(cls, group: int) -> str:
        """Vigila memoria y número de procesos: macOS no aplica esos límites por sí solo."""
        while True:
            await asyncio.sleep(0.4)
            family = cls._family(group)
            if len(family) > MAX_PROCESSES:
                return f"detenido por crear más de {MAX_PROCESSES} procesos"
            memory = 0
            for pid in family:
                try:
                    memory += psutil.Process(pid).memory_info().rss
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    continue
            if memory > MAX_MEMORY:
                return f"detenido por usar más de {MAX_MEMORY // 1024**3} GB de memoria"

    @staticmethod
    def _kill(pid: int) -> None:
        try:
            os.killpg(pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
