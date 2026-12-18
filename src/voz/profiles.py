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
    "podcast": VoiceProfile(
        name="podcast",
        label="Podcast / Voiceover",
        description="Voz encorpada, quente e presente, nivelada no padrão -16 LUFS.",
        target_lufs=-16.0,
        target_tp=-1.5,
        target_lra=11.0,
        filters=(
            "highpass=f=80",
            "afftdn=nf=-25:tn=1",
            "equalizer=f=180:t=q:w=1.2:g=2",
            "equalizer=f=350:t=q:w=1.5:g=-2.5",
            "equalizer=f=3500:t=q:w=1.2:g=2.5",
            "treble=g=1.5:f=9000",
            "deesser=i=0.25:m=0.5:f=0.5:s=o",
            "acompressor=threshold=-20dB:ratio=3:attack=5:release=120:makeup=2",
        ),
    ),
    "youtube": VoiceProfile(
        name="youtube",
        label="YouTube / Narração",
        description="Mais brilho, clareza e impacto para vídeos (-14 LUFS).",
        target_lufs=-14.0,
        target_tp=-1.0,
        target_lra=11.0,
        filters=(
            "highpass=f=85",
            "afftdn=nf=-24:tn=1",
            "equalizer=f=160:t=q:w=1.2:g=1.5",
            "equalizer=f=320:t=q:w=1.5:g=-3",
            "equalizer=f=3800:t=q:w=1.2:g=3.5",
            "treble=g=2:f=9500",
            "deesser=i=0.3:m=0.5:f=0.5:s=o",
            "acompressor=threshold=-18dB:ratio=3.5:attack=4:release=100:makeup=2.5",
        ),
    ),
    "reuniao": VoiceProfile(
        name="reuniao",
        label="Reunião / Aula",
        description="Foco em inteligibilidade e remoção de ruído de fundo (-18 LUFS).",
        target_lufs=-18.0,
        target_tp=-1.5,
        target_lra=9.0,
        filters=(
            "highpass=f=100",
            "afftdn=nf=-22:tn=1",
            "agate=threshold=-42dB:ratio=2.5:attack=10:release=250",
            "equalizer=f=350:t=q:w=1.4:g=-2",
            "equalizer=f=3000:t=q:w=1.2:g=3",
            "acompressor=threshold=-22dB:ratio=4:attack=5:release=120:makeup=3",
        ),
    ),
    "natural": VoiceProfile(
        name="natural",
        label="Limpeza Leve",
        description="Remove graves indesejados e ruído sutil mantendo o timbre original (-16 LUFS).",
        target_lufs=-16.0,
        target_tp=-1.5,
        target_lra=12.0,
        filters=(
            "highpass=f=75",
            "afftdn=nf=-28:tn=1",
            "acompressor=threshold=-22dB:ratio=2:attack=10:release=150:makeup=1",
        ),
    ),
}

DEFAULT_PROFILE = "podcast"


def get_profile(name: str) -> VoiceProfile:
    """Obtém um perfil pelo nome (case-insensitive) ou lança ValueError."""
    key = name.strip().lower()
    if key not in PROFILES:
        valid = ", ".join(PROFILES.keys())
        raise ValueError(f"Perfil desconhecido '{name}'. Opções válidas: {valid}")
    return PROFILES[key]
