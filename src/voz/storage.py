"""Gerenciamento de armazenamento de gravações por pasta de perfil."""

from dataclasses import dataclass
from pathlib import Path
import shutil
import subprocess
import wave

from voz.profiles import PROFILES


@dataclass
class RecordingEntry:
    """Entrada de gravação ou áudio importado."""

    name: str
    folder: Path
    original_path: Path
    treated_wav: Path
    treated_mp3: Path | None
    duration_sec: float
    profile_name: str


def get_music_dir() -> Path:
    """Retorna a pasta de Músicas do usuário (via xdg-user-dir ou fallback)."""
    if shutil.which("xdg-user-dir"):
        proc = subprocess.run(
            ["xdg-user-dir", "MUSIC"],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode == 0:
            candidate = proc.stdout.strip()
            if candidate:
                return Path(candidate).expanduser()

    for name in ("Músicas", "Music"):
        p = Path.home() / name
        if p.exists():
            return p
    return Path.home() / "Músicas"


def get_recordings_root() -> Path:
    """Retorna a pasta raiz padrão das gravações do Veludo."""
    return get_music_dir() / "veludo"


def profile_entry_dir(base_dir: Path, profile_name: str, entry_name: str) -> Path:
    """Retorna o caminho <base_dir>/<perfil>/<entry_name>."""
    return base_dir / profile_name / entry_name


def wav_duration(path: Path) -> float:
    """Calcula a duração em segundos de um arquivo WAV válido."""
    if not path.exists() or path.suffix.lower() != ".wav":
        return 0.0
    try:
        with wave.open(str(path), "rb") as wf:
            frames = wf.getnframes()
            rate = wf.getframerate()
            return frames / rate if rate > 0 else 0.0
    except (wave.Error, EOFError, OSError):
        return 0.0


def _build_entry(folder: Path, profile_name: str) -> RecordingEntry | None:
    if not folder.is_dir():
        return None
    orig = folder / "original.wav"
    if not orig.exists():
        originals = [p for p in folder.glob("original.*") if p.is_file()]
        if not originals:
            return None
        orig = originals[0]
    treated_wav = folder / "tratado.wav"
    treated_mp3 = folder / "tratado.mp3"
    dur = wav_duration(treated_wav if treated_wav.exists() else orig)
    return RecordingEntry(
        name=folder.name,
        folder=folder,
        original_path=orig,
        treated_wav=treated_wav,
        treated_mp3=treated_mp3 if treated_mp3.exists() else None,
        duration_sec=dur,
        profile_name=profile_name,
    )


def scan_recordings(base_dir: Path) -> list[RecordingEntry]:
    """Lista gravações em <base_dir>/<perfil>/<nome> ordenadas da mais recente para a mais antiga."""
    if not base_dir.exists():
        return []

    entries: list[RecordingEntry] = []
    for item in base_dir.iterdir():
        if not item.is_dir():
            continue
        # Se for uma pasta de perfil (ou contiver subpastas de gravação)
        direct = _build_entry(item, profile_name="-")
        if direct is not None:
            entries.append(direct)
            continue

        profile_label = item.name if item.name in PROFILES else item.name
        for sub in item.iterdir():
            entry = _build_entry(sub, profile_name=profile_label)
            if entry is not None:
                entries.append(entry)

    entries.sort(key=lambda e: e.name, reverse=True)
    return entries


def delete_recording(folder: Path) -> None:
    """Remove permanentemente uma pasta de gravação."""
    if not folder.exists() or not folder.is_dir():
        raise FileNotFoundError(f"Gravação não encontrada: {folder}")
    shutil.rmtree(folder)
