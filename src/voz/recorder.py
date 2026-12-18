"""Captura de áudio do microfone com medidor de nível em tempo real."""

from array import array
from dataclasses import dataclass
import math
from pathlib import Path
import select
import shutil
import signal
import subprocess
import sys
import termios
import time
import tty
import wave

SAMPLE_RATE = 48000
CHANNELS = 1
SAMPLE_WIDTH = 2  # 16-bit signed PCM (s16le)
CHUNK_FRAMES = 2400  # 50 ms em 48 kHz
CHUNK_BYTES = CHUNK_FRAMES * CHANNELS * SAMPLE_WIDTH


@dataclass(frozen=True)
class AudioSource:
    """Dispositivo de entrada de áudio listado pelo PipeWire/PulseAudio."""

    index: str
    name: str
    is_monitor: bool


@dataclass(frozen=True)
class RecordingResult:
    """Resultado de uma gravação concluída."""

    wav_path: Path
    duration_sec: float
    peak_db: float
    rms_db: float


def list_sources(include_monitors: bool = False) -> list[AudioSource]:
    """Lista os microfones disponíveis via pactl."""
    if not shutil.which("pactl"):
        return []
    proc = subprocess.run(
        ["pactl", "list", "short", "sources"],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        return []

    sources: list[AudioSource] = []
    for line in proc.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) < 2:
            continue
        idx, name = parts[0].strip(), parts[1].strip()
        is_mon = ".monitor" in name
        if is_mon and not include_monitors:
            continue
        sources.append(AudioSource(index=idx, name=name, is_monitor=is_mon))
    return sources


def compute_levels_db(pcm_bytes: bytes) -> tuple[float, float]:
    """Calcula (rms_db, peak_db) de um bloco PCM 16-bit signed little-endian."""
    if len(pcm_bytes) < 2:
        return (-96.0, -96.0)
    samples = array("h")
    samples.frombytes(pcm_bytes[: len(pcm_bytes) - (len(pcm_bytes) % 2)])
    if sys.byteorder != "little":
        samples.byteswap()
    if not samples:
        return (-96.0, -96.0)

    peak = 0
    sum_sq = 0.0
    for s in samples:
        val = abs(s)
        if val > peak:
            peak = val
        sum_sq += s * s

    rms = math.sqrt(sum_sq / len(samples))
    max_val = 32768.0
    rms_db = 20.0 * math.log10(rms / max_val) if rms > 0 else -96.0
    peak_db = 20.0 * math.log10(peak / max_val) if peak > 0 else -96.0
    return (max(-96.0, rms_db), max(-96.0, peak_db))


def _format_vu_bar(rms_db: float, peak_db: float, width: int = 24) -> str:
    """Formata barra visual colorida do medidor de volume."""
    norm = max(0.0, min(1.0, (rms_db + 60.0) / 60.0))
    filled = int(round(norm * width))
    empty = width - filled

    if peak_db >= -1.5:
        color = "\033[91m"  # Vermelho (clipping)
        clip = " CLIP!"
    elif rms_db >= -12.0:
        color = "\033[93m"  # Amarelo
        clip = ""
    else:
        color = "\033[92m"  # Verde
        clip = ""

    reset = "\033[0m"
    bar = f"{color}{'█' * filled}{reset}{'░' * empty}"
    return f"[{bar}] {rms_db:5.1f} dB{clip}"


def _build_record_cmd(device: str | None) -> list[str]:
    if shutil.which("parec"):
        cmd = [
            "parec",
            "--latency-msec=50",
            "--format=s16le",
            f"--rate={SAMPLE_RATE}",
            f"--channels={CHANNELS}",
            "--raw",
        ]
        if device:
            cmd.append(f"--device={device}")
        return cmd
    if shutil.which("pw-record"):
        cmd = [
            "pw-record",
            f"--rate={SAMPLE_RATE}",
            f"--channels={CHANNELS}",
            "--format=s16",
        ]
        if device:
            cmd.extend(["--target", device])
        cmd.append("-")
        return cmd
    raise RuntimeError(
        "Nenhum gravador compatível encontrado (parec ou pw-record). "
        "Instale pulseaudio-utils ou pipewire."
    )


def record_audio(
    output_wav: Path,
    device: str | None = None,
    max_seconds: float | None = None,
) -> RecordingResult:
    """Grava áudio do microfone até o usuário pressionar ENTER (ou Ctrl+C)."""
    output_wav.parent.mkdir(parents=True, exist_ok=True)
    cmd = _build_record_cmd(device)

    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert proc.stdout is not None

    stop_requested = False

    def _handle_sigint(_signum: int, _frame: object) -> None:
        nonlocal stop_requested
        stop_requested = True

    old_sigint = signal.getsignal(signal.SIGINT)
    signal.signal(signal.SIGINT, _handle_sigint)

    is_tty = sys.stdin.isatty()
    old_termios = None
    if is_tty:
        old_termios = termios.tcgetattr(sys.stdin.fileno())
        tty.setcbreak(sys.stdin.fileno())

    total_frames = 0
    max_peak_db = -96.0
    rms_samples: list[float] = []
    start_time = time.monotonic()

    try:
        with wave.open(str(output_wav), "wb") as wf:
            wf.setnchannels(CHANNELS)
            wf.setsampwidth(SAMPLE_WIDTH)
            wf.setframerate(SAMPLE_RATE)

            while not stop_requested:
                if max_seconds is not None and (time.monotonic() - start_time) >= max_seconds:
                    break

                watch_fds = [proc.stdout.fileno()]
                if is_tty:
                    watch_fds.append(sys.stdin.fileno())

                ready, _, _ = select.select(watch_fds, [], [], 0.1)

                if is_tty and sys.stdin.fileno() in ready:
                    ch = sys.stdin.read(1)
                    if ch in ("\n", "\r", "q", "Q", " "):
                        break

                if proc.stdout.fileno() in ready:
                    chunk = proc.stdout.read(CHUNK_BYTES)
                    if not chunk:
                        break
                    # Garante alinhamento de 2 bytes por amostra
                    usable = len(chunk) - (len(chunk) % SAMPLE_WIDTH)
                    if usable <= 0:
                        continue
                    pcm = chunk[:usable]
                    wf.writeframes(pcm)
                    total_frames += usable // (CHANNELS * SAMPLE_WIDTH)

                    rms_db, peak_db = compute_levels_db(pcm)
                    rms_samples.append(rms_db)
                    if peak_db > max_peak_db:
                        max_peak_db = peak_db

                    elapsed = total_frames / SAMPLE_RATE
                    mins, secs = divmod(elapsed, 60.0)
                    vu = _format_vu_bar(rms_db, peak_db)
                    hint = "ENTER para parar" if is_tty else "Ctrl+C para parar"
                    sys.stdout.write(
                        f"\r\033[K\033[91m●\033[0m REC {int(mins):02d}:{secs:04.1f}  {vu}  ({hint})"
                    )
                    sys.stdout.flush()
    finally:
        signal.signal(signal.SIGINT, old_sigint)
        if is_tty and old_termios is not None:
            termios.tcsetattr(sys.stdin.fileno(), termios.TCSADRAIN, old_termios)

        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()

        if is_tty:
            sys.stdout.write("\n")
            sys.stdout.flush()

    if total_frames == 0:
        stderr_msg = proc.stderr.read().decode(errors="replace").strip() if proc.stderr else ""
        raise RuntimeError(f"Nenhum áudio foi capturado. {stderr_msg}".strip())

    duration = total_frames / SAMPLE_RATE
    avg_rms = sum(rms_samples) / len(rms_samples) if rms_samples else -96.0
    return RecordingResult(
        wav_path=output_wav,
        duration_sec=duration,
        peak_db=max_peak_db,
        rms_db=avg_rms,
    )
