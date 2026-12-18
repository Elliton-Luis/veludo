"""Perfis prontos de tratamento de voz."""

from dataclasses import dataclass


@dataclass(frozen=True)
class VoiceProfile:
    """Configuração de cadeia de filtros e normalização para um perfil de voz."""

    name: str
    label: str
    description: str
    target_lufs: float
    target_tp: float
    target_lra: float
    filters: tuple[str, ...]

    def build_filter_chain(self) -> str:
        """Retorna a cadeia de filtros FFmpeg antes do estágio de loudnorm."""
        return ",".join(self.filters)


PROFILES: dict[str, VoiceProfile] = {
    "natural": VoiceProfile(
        name="natural",
        label="Limpo e Claro",
        description="Som aberto, natural e cristalino, sem efeito de caixa nem volume exagerado (-18 LUFS).",
        target_lufs=-18.0,
        target_tp=-1.5,
        target_lra=14.0,
        filters=(
            "highpass=f=75",
            "afftdn=nf=-48:nr=5:nt=w",
            "equalizer=f=260:t=q:w=1.0:g=-1.5",
            "treble=g=1.2:f=6500",
            "acompressor=threshold=-18dB:ratio=1.8:attack=15:release=220:makeup=1",
        ),
    ),
    "podcast": VoiceProfile(
        name="podcast",
        label="Podcast / Voiceover",
        description="Voz limpa e equilibrada com leve presença e dinâmica natural (-16 LUFS).",
        target_lufs=-16.0,
        target_tp=-1.5,
        target_lra=13.0,
        filters=(
            "highpass=f=80",
            "afftdn=nf=-45:nr=6:nt=w",
            "equalizer=f=280:t=q:w=1.1:g=-2.0",
            "equalizer=f=4500:t=q:w=1.0:g=1.5",
            "treble=g=1.5:f=8000",
            "acompressor=threshold=-18dB:ratio=2.2:attack=12:release=200:makeup=1",
        ),
    ),
    "youtube": VoiceProfile(
        name="youtube",
        label="YouTube / Narração",
        description="Narração nítida e aberta para vídeos, sem compressão agressiva (-15 LUFS).",
        target_lufs=-15.0,
        target_tp=-1.2,
        target_lra=13.0,
        filters=(
            "highpass=f=85",
            "afftdn=nf=-45:nr=6:nt=w",
            "equalizer=f=280:t=q:w=1.1:g=-2.0",
            "equalizer=f=4200:t=q:w=1.0:g=2.0",
            "treble=g=1.8:f=8000",
            "acompressor=threshold=-17dB:ratio=2.5:attack=10:release=180:makeup=1.5",
        ),
    ),
    "reuniao": VoiceProfile(
        name="reuniao",
        label="Reunião / Aula",
        description="Foco em clareza da fala e redução suave de ruído de fundo (-18 LUFS).",
        target_lufs=-18.0,
        target_tp=-1.5,
        target_lra=12.0,
        filters=(
            "highpass=f=95",
            "afftdn=nf=-40:nr=8:nt=w",
            "equalizer=f=300:t=q:w=1.2:g=-2.0",
            "equalizer=f=3500:t=q:w=1.0:g=1.8",
            "acompressor=threshold=-20dB:ratio=2.5:attack=12:release=200:makeup=1.5",
        ),
    ),
}

DEFAULT_PROFILE = "natural"


def get_profile(name: str) -> VoiceProfile:
    """Obtém um perfil pelo nome (case-insensitive) ou lança ValueError."""
    key = name.strip().lower()
    if key not in PROFILES:
        valid = ", ".join(PROFILES.keys())
        raise ValueError(f"Perfil desconhecido '{name}'. Opções válidas: {valid}")
    return PROFILES[key]
