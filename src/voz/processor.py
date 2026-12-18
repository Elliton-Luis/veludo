"""Pipeline de tratamento de voz usando FFmpeg (2-pass loudnorm + EQ/denoiser/compressor)."""

from dataclasses import dataclass
import json
from pathlib import Path
import re
import shutil
import subprocess

from voz.profiles import VoiceProfile


@dataclass(frozen=True)
class ProcessResult:
    """Resultado do processamento de áudio."""

    input_path: Path
    wav_path: Path
    mp3_path: Path | None
    profile: VoiceProfile
    input_lufs: float | None
    output_lufs: float | None
    output_tp: float | None


def _ensure_ffmpeg() -> None:
    if not shutil.which("ffmpeg"):
        raise RuntimeError("FFmpeg não encontrado no PATH. Instale o pacote ffmpeg.")


def _extract_loudnorm_json(stderr: str) -> dict[str, str] | None:
    """Extrai o bloco JSON emitido pelo filtro loudnorm no stderr do FFmpeg."""
    matches = re.findall(r"\{[^{}]*\"input_i\"[^{}]*\}", stderr, flags=re.DOTALL)
    if not matches:
        return None
    try:
        data = json.loads(matches[-1])
    except json.JSONDecodeError:
        return None
    return {k: str(v) for k, v in data.items()}


def _is_finite_metric(val: str | None) -> bool:
    if not val:
        return False
    try:
        num = float(val)
    except ValueError:
        return False
    return abs(num) < 90.0  # -inf ou -99.0 indica silêncio absoluto


def _to_float(val: str | None) -> float | None:
    if not val:
        return None
    try:
        num = float(val)
    except ValueError:
        return None
    return num if abs(num) < 90.0 else None


def process_audio(
    input_path: Path,
    output_wav: Path,
    profile: VoiceProfile,
    output_mp3: Path | None = None,
    mp3_bitrate: str = "192k",
) -> ProcessResult:
    """Aplica o perfil de voz e normaliza em 2 passagens (EBU R128), gerando WAV e MP3."""
    _ensure_ffmpeg()
    if not input_path.exists():
        raise FileNotFoundError(f"Arquivo de entrada não encontrado: {input_path}")

    output_wav.parent.mkdir(parents=True, exist_ok=True)
    chain = profile.build_filter_chain()
    ln_base = (
        f"loudnorm=I={profile.target_lufs}:TP={profile.target_tp}:LRA={profile.target_lra}"
    )

    # Passagem 1: análise da cadeia + loudnorm
    pass1_cmd = [
        "ffmpeg",
        "-hide_banner",
        "-nostats",
        "-y",
        "-i",
        str(input_path),
        "-af",
        f"{chain},{ln_base}:print_format=json",
        "-f",
        "null",
        "-",
    ]
    pass1 = subprocess.run(pass1_cmd, capture_output=True, text=True, check=False)
    if pass1.returncode != 0:
        raise RuntimeError(f"Erro na análise FFmpeg:\n{pass1.stderr.strip()}")

    metrics = _extract_loudnorm_json(pass1.stderr)
    use_two_pass = (
        metrics is not None
        and _is_finite_metric(metrics.get("input_i"))
        and _is_finite_metric(metrics.get("input_tp"))
        and _is_finite_metric(metrics.get("input_lra"))
        and _is_finite_metric(metrics.get("input_thresh"))
        and _is_finite_metric(metrics.get("target_offset"))
    )

    if use_two_pass and metrics is not None:
        ln_pass2 = (
            f"{ln_base}:"
            f"measured_I={metrics['input_i']}:"
            f"measured_TP={metrics['input_tp']}:"
            f"measured_LRA={metrics['input_lra']}:"
            f"measured_thresh={metrics['input_thresh']}:"
            f"offset={metrics['target_offset']}:"
            "linear=true:print_format=json"
        )
    else:
        ln_pass2 = f"{ln_base}:print_format=json"

    # Passagem 2: renderização final para WAV 48kHz mono 16-bit
    pass2_cmd = [
        "ffmpeg",
        "-hide_banner",
        "-nostats",
        "-y",
        "-i",
        str(input_path),
        "-af",
        f"{chain},{ln_pass2}",
        "-ar",
        "48000",
        "-ac",
        "1",
        "-c:a",
        "pcm_s16le",
        str(output_wav),
    ]
    pass2 = subprocess.run(pass2_cmd, capture_output=True, text=True, check=False)
    if pass2.returncode != 0:
        raise RuntimeError(f"Erro ao processar áudio no FFmpeg:\n{pass2.stderr.strip()}")

    out_metrics = _extract_loudnorm_json(pass2.stderr)

    # Exportação rápida para MP3 a partir do WAV tratado
    final_mp3: Path | None = None
    if output_mp3 is not None:
        output_mp3.parent.mkdir(parents=True, exist_ok=True)
        mp3_cmd = [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(output_wav),
            "-c:a",
            "libmp3lame",
            "-b:a",
            mp3_bitrate,
            str(output_mp3),
        ]
        mp3_proc = subprocess.run(mp3_cmd, capture_output=True, text=True, check=False)
        if mp3_proc.returncode != 0:
            raise RuntimeError(f"Erro ao exportar MP3:\n{mp3_proc.stderr.strip()}")
        final_mp3 = output_mp3

    return ProcessResult(
        input_path=input_path,
        wav_path=output_wav,
        mp3_path=final_mp3,
        profile=profile,
        input_lufs=_to_float(metrics.get("input_i")) if metrics else None,
        output_lufs=_to_float(out_metrics.get("output_i")) if out_metrics else None,
        output_tp=_to_float(out_metrics.get("output_tp")) if out_metrics else None,
    )
