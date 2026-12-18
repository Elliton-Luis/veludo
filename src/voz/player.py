"""Reprodução de áudio e comparação interativa Antes vs Depois (A/B)."""

from pathlib import Path
import select
import shutil
import subprocess
import sys
import termios
import time
import tty


def _ensure_ffplay() -> None:
    if not shutil.which("ffplay"):
        raise RuntimeError("ffplay não encontrado no PATH (parte do pacote ffmpeg).")


def _spawn_ffplay(path: Path, start_sec: float = 0.0) -> subprocess.Popen[bytes]:
    cmd = [
        "ffplay",
        "-nodisp",
        "-autoexit",
        "-loglevel",
        "quiet",
        "-ss",
        f"{max(0.0, start_sec):.2f}",
        str(path),
    ]
    return subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _stop_proc(proc: subprocess.Popen[bytes] | None) -> None:
    if proc is None or proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=1.5)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()


def play_file(path: Path, label: str = "Áudio") -> None:
    """Reproduz um arquivo de áudio até o fim ou até o usuário pressionar ENTER/q."""
    _ensure_ffplay()
    if not path.exists():
        raise FileNotFoundError(f"Arquivo não encontrado: {path}")

    proc = _spawn_ffplay(path)
    is_tty = sys.stdin.isatty()
    old_termios = None
    if is_tty:
        old_termios = termios.tcgetattr(sys.stdin.fileno())
        tty.setcbreak(sys.stdin.fileno())

    start = time.monotonic()
    try:
        while proc.poll() is None:
            elapsed = time.monotonic() - start
            sys.stdout.write(
                f"\r\033[K▶ Tocando {label} ({elapsed:4.1f}s)  [ENTER ou q para parar]"
            )
            sys.stdout.flush()
            if is_tty:
                ready, _, _ = select.select([sys.stdin.fileno()], [], [], 0.1)
                if ready:
                    ch = sys.stdin.read(1)
                    if ch in ("\n", "\r", "q", "Q", " "):
                        break
            else:
                time.sleep(0.1)
    except KeyboardInterrupt:
        pass
    finally:
        if is_tty and old_termios is not None:
            termios.tcsetattr(sys.stdin.fileno(), termios.TCSADRAIN, old_termios)
        _stop_proc(proc)
        sys.stdout.write("\r\033[K")
        sys.stdout.flush()


def compare_ab(original_path: Path, treated_path: Path) -> None:
    """Comparador interativo A/B que alterna entre Original e Tratado no mesmo ponto."""
    _ensure_ffplay()
    if not original_path.exists():
        raise FileNotFoundError(f"Arquivo original não encontrado: {original_path}")
    if not treated_path.exists():
        raise FileNotFoundError(f"Arquivo tratado não encontrado: {treated_path}")

    if not sys.stdin.isatty():
        play_file(original_path, "Original (A)")
        play_file(treated_path, "Tratado (B)")
        return

    print("\nComparação A/B em tempo real:")
    print("  [A / 1] Ouvir Original   [B / 2] Ouvir Tratado")
    print("  [SPACE] Alternar A <-> B [R] Reiniciar   [ENTER / Q] Voltar\n")

    current_mode = "B"  # Começa no Tratado para impacto imediato
    offset = 0.0
    segment_start = time.monotonic()
    proc = _spawn_ffplay(treated_path, offset)

    old_termios = termios.tcgetattr(sys.stdin.fileno())
    tty.setcbreak(sys.stdin.fileno())

    try:
        while True:
            if proc.poll() is not None:
                # Terminou o áudio naturalmente
                break

            pos = offset + (time.monotonic() - segment_start)
            tag = (
                "\033[93m[A] ORIGINAL\033[0m"
                if current_mode == "A"
                else "\033[92m[B] TRATADO\033[0m"
            )
            sys.stdout.write(f"\r\033[K▶ {tag}  {pos:5.1f}s   (SPACE alterna | R reinicia | Q sai)")
            sys.stdout.flush()

            ready, _, _ = select.select([sys.stdin.fileno()], [], [], 0.1)
            if not ready:
                continue

            ch = sys.stdin.read(1).lower()
            if ch in ("\n", "\r", "q"):
                break

            new_mode = current_mode
            new_offset = pos
            if ch == " ":
                new_mode = "A" if current_mode == "B" else "B"
            elif ch in ("a", "1"):
                new_mode = "A"
            elif ch in ("b", "2"):
                new_mode = "B"
            elif ch == "r":
                new_offset = 0.0
            else:
                continue

            if new_mode != current_mode or ch == "r":
                _stop_proc(proc)
                current_mode = new_mode
                offset = new_offset
                segment_start = time.monotonic()
                target = original_path if current_mode == "A" else treated_path
                proc = _spawn_ffplay(target, offset)
    except KeyboardInterrupt:
        pass
    finally:
        termios.tcsetattr(sys.stdin.fileno(), termios.TCSADRAIN, old_termios)
        _stop_proc(proc)
        sys.stdout.write("\r\033[K")
        sys.stdout.flush()
