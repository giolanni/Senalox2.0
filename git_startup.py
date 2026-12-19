"""Aggiornamento prima dell'avvio della GUI e da VS Code. Solo fast-forward."""
import os
from pathlib import Path
import queue
import signal
import subprocess as sp
import sys
import threading
import time

ROOT = Path(__file__).resolve().parent
IDLE_SECONDS = 15
ENV = dict(os.environ, GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="false")
ENV.pop("GIT_ASKPASS", None)
ENV.pop("SSH_ASKPASS", None)


def message(text, color):
    if os.name == "nt" and sys.stdout.isatty():
        import ctypes
        kernel = ctypes.windll.kernel32
        handle = kernel.GetStdHandle(-11)
        kernel.SetConsoleTextAttribute(handle, color)
        try:
            print(text, flush=True)
        finally:
            kernel.SetConsoleTextAttribute(handle, 7)
    else:
        print(text, flush=True)


def git(*args):
    result = sp.run(["git", *args], cwd=ROOT, env=ENV, stdin=sp.DEVNULL,
                    stdout=sp.PIPE, stderr=sp.STDOUT, text=True, errors="replace")
    if result.returncode:
        raise RuntimeError(result.stdout.strip() or "Comando Git non riuscito")
    return result.stdout.strip()


def stop_fetch(proc):
    if proc.poll() is not None:
        return
    if os.name == "nt":
        try:
            sp.run(["taskkill.exe", "/PID", str(proc.pid), "/T", "/F"],
                   stdout=sp.DEVNULL, stderr=sp.DEVNULL, timeout=3)
        except (OSError, sp.TimeoutExpired):
            pass
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    if proc.poll() is None:
        proc.kill()
    proc.wait()


def fetch():
    # --progress forces Git to report activity even through a pipe.
    proc = sp.Popen(["git", "fetch", "--progress", "--no-auto-maintenance",
                     "--no-write-fetch-head", "--no-recurse-submodules"],
                    cwd=ROOT, env=ENV, stdin=sp.DEVNULL, stdout=sp.PIPE,
                    stderr=sp.STDOUT, start_new_session=os.name != "nt")
    events = queue.Queue()

    def read_progress():
        with proc.stdout:
            for chunk in iter(lambda: proc.stdout.read1(4096), b""):
                events.put(chunk)

    reader = threading.Thread(target=read_progress, daemon=True)
    reader.start()
    try:
        deadline = time.monotonic() + IDLE_SECONDS
        while True:
            try:
                chunk = events.get(timeout=0.1)
            except queue.Empty:
                if proc.poll() is not None:
                    reader.join(timeout=0.2)
                    if events.empty():
                        break
                elif time.monotonic() >= deadline:
                    raise TimeoutError(f"Nessun segnale da Git per {IDLE_SECONDS} secondi.")
            else:
                deadline = time.monotonic() + IDLE_SECONDS
                print(chunk.decode("utf-8", "replace"), end="", flush=True)
        if proc.returncode:
            raise RuntimeError(f"Download Git fallito (codice {proc.returncode}).")
    finally:
        stop_fetch(proc)


def update():
    git_dir = Path(git("rev-parse", "--absolute-git-dir"))
    # Serialize automatic launches from Explorer and VS Code on Windows.
    with (git_dir / "gui-startup.lock").open("a+b") as lock:
        if os.name == "nt":
            import msvcrt
            lock.seek(0)
            try:
                msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
            except OSError:
                raise RuntimeError("Altro aggiornamento in corso. Controllare prima di lavorare.")
        branch = git("symbolic-ref", "--short", "HEAD")
        upstream = git("rev-parse", "--symbolic-full-name", "@{upstream}")
        if not upstream.startswith("refs/remotes/"):
            raise RuntimeError("Branch remoto non configurato.")
        print(f"Aggiornamento {branch} da {upstream[13:]}...", flush=True)
        fetch()
        if git("symbolic-ref", "--short", "HEAD") != branch:
            raise RuntimeError("Branch cambiato durante il download.")
        if any((git_dir / entry).exists() for entry in
               ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge", "rebase-apply")):
            raise RuntimeError("Operazione Git locale in corso.")
        # Never kill Git while it is changing the working tree.
        before = git("rev-parse", "HEAD")
        git("merge", "--ff-only", "--no-autostash", upstream)
        after = git("rev-parse", "HEAD")
        state = "Aggiornamento applicato" if before != after else "Nessun aggiornamento da applicare"
        message(f"{state} - {branch} ({after[:8]})", 10)


def main():
    try:
        update()
        return 0
    except (OSError, RuntimeError) as exc:
        message(f"Aggiornamento non completato. Verificare la copia locale.\n{exc}", 12)
        if "--gui" in sys.argv:
            time.sleep(2)
        return 124 if isinstance(exc, TimeoutError) else 1


if __name__ == "__main__":
    sys.exit(main())
