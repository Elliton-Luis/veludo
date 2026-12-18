"""Interface de linha de comando do voz."""

import argparse
from datetime import datetime
from pathlib import Path
import re
import sys

from voz import __version__
from voz.player import compare_ab, play_file
from voz.processor import ProcessResult, process_audio
from voz.profiles import DEFAULT_PROFILE, PROFILES, VoiceProfile, get_profile
from voz.recorder import list_sources, record_audio
from voz.storage import delete_recording, get_recordings_root, profile_entry_dir, scan_recordings
from voz.tui import launch_tui

DEFAULT_RECORDINGS_DIR = get_recordings_root()


def _slugify(text: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "_", text.strip())
    return cleaned.strip("_") or "voz"


def _print_banner() -> None:
    print(f"\033[1mveludo\033[0m v{__version__} — Estúdio de voz no terminal")


def _print_process_summary(res: ProcessResult) -> None:
    print(f"\n\033[92m✓ Áudio tratado com perfil '{res.profile.label}'\033[0m")
    if res.input_lufs is not None and res.output_lufs is not None:
        tp_str = f" | Pico: {res.output_tp:.1f} dBTP" if res.output_tp is not None else ""
        print(f"  Volume: {res.input_lufs:.1f} LUFS → {res.output_lufs:.1f} LUFS{tp_str}")
    print(f"  WAV: {res.wav_path}")
    if res.mp3_path:
        print(f"  MP3: {res.mp3_path}")


def _post_menu(
    original_path: Path,
    result: ProcessResult,
    export_mp3: bool,
) -> ProcessResult:
    """Menu interativo pós-processamento para ouvir, comparar A/B ou trocar perfil."""
    if not sys.stdin.isatty():
        return result

    current = result
    profile_keys = list(PROFILES.keys())

    while True:
        print("\nO que deseja fazer?")
        print("  [1] Ouvir Original")
        print("  [2] Ouvir Tratado")
        print("  [3] Comparar A/B em tempo real")
        print("  [4] Testar outro perfil")
        print("  [Enter] Concluir e sair")

        try:
            choice = input("Escolha: ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print()
            break

        if choice in ("", "0", "q", "sair"):
            break
        if choice == "1":
            play_file(original_path, "Original")
        elif choice == "2":
            play_file(current.wav_path, f"Tratado ({current.profile.name})")
        elif choice == "3":
            compare_ab(original_path, current.wav_path)
        elif choice == "4":
            print("\nPerfis disponíveis:")
            for idx, key in enumerate(profile_keys, start=1):
                p = PROFILES[key]
                marker = " (atual)" if key == current.profile.name else ""
                print(f"  [{idx}] {key:<8} — {p.label}{marker}")
            try:
                p_in = input("Número ou nome do perfil: ").strip().lower()
            except (EOFError, KeyboardInterrupt):
                print()
                continue
            if not p_in:
                continue
            selected: VoiceProfile | None = None
            if p_in.isdigit():
                idx = int(p_in) - 1
                if 0 <= idx < len(profile_keys):
                    selected = PROFILES[profile_keys[idx]]
            elif p_in in PROFILES:
                selected = PROFILES[p_in]

            if selected is None:
                print("Perfil inválido.")
                continue

            print(f"Reprocessando com perfil '{selected.name}'...")
            current = process_audio(
                input_path=original_path,
                output_wav=current.wav_path,
                profile=selected,
                output_mp3=current.mp3_path if export_mp3 else None,
            )
            _print_process_summary(current)
        else:
            print("Opção inválida.")

    return current


def _cmd_gravar(args: argparse.Namespace) -> int:
    profile = get_profile(args.perfil)
    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    base_name = f"{timestamp}_{_slugify(args.nome)}" if args.nome else timestamp

    out_dir = (
        Path(args.saida)
        if args.saida
        else profile_entry_dir(DEFAULT_RECORDINGS_DIR, profile.name, base_name)
    )
    out_dir.mkdir(parents=True, exist_ok=True)

    original_wav = out_dir / "original.wav"
    treated_wav = out_dir / "tratado.wav"
    treated_mp3 = None if args.sem_mp3 else (out_dir / "tratado.mp3")

    _print_banner()
    print(f"Perfil: \033[1m{profile.label}\033[0m | Pasta: {out_dir}")
    print("Gravando... Fale normalmente no microfone.\n")

    rec = record_audio(
        output_wav=original_wav,
        device=args.mic,
        max_seconds=args.tempo,
    )
    print(
        f"Gravação concluída ({rec.duration_sec:.1f}s | RMS médio: {rec.rms_db:.1f} dB | Pico: {rec.peak_db:.1f} dB)."
    )
    print("Aplicando tratamento de estúdio...")

    res = process_audio(
        input_path=original_wav,
        output_wav=treated_wav,
        profile=profile,
        output_mp3=treated_mp3,
    )
    _print_process_summary(res)

    if not args.sem_menu:
        _post_menu(original_wav, res, export_mp3=not args.sem_mp3)
    return 0


def _cmd_tratar(args: argparse.Namespace) -> int:
    profile = get_profile(args.perfil)
    input_path = Path(args.arquivo).expanduser().resolve()
    if not input_path.exists():
        print(f"Erro: arquivo não encontrado: {input_path}", file=sys.stderr)
        return 1

    out_dir = (
        Path(args.saida).expanduser().resolve()
        if args.saida
        else profile_entry_dir(DEFAULT_RECORDINGS_DIR, profile.name, input_path.stem)
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    treated_wav = out_dir / "tratado.wav"
    treated_mp3 = None if args.sem_mp3 else (out_dir / "tratado.mp3")

    _print_banner()
    print(f"Importando: {input_path.name} | Perfil: \033[1m{profile.label}\033[0m")
    print("Processando...")

    res = process_audio(
        input_path=input_path,
        output_wav=treated_wav,
        profile=profile,
        output_mp3=treated_mp3,
    )
    _print_process_summary(res)

    if not args.sem_menu:
        _post_menu(input_path, res, export_mp3=not args.sem_mp3)
    return 0


def _cmd_comparar(args: argparse.Namespace) -> int:
    compare_ab(Path(args.original).expanduser(), Path(args.tratado).expanduser())
    return 0


def _cmd_perfis(_args: argparse.Namespace) -> int:
    print("Perfis disponíveis:\n")
    for key, p in PROFILES.items():
        default_tag = " (padrão)" if key == DEFAULT_PROFILE else ""
        print(f"  \033[1m{key}\033[0m{default_tag} — {p.label}")
        print(f"    {p.description}\n")
    return 0


def _cmd_dispositivos(args: argparse.Namespace) -> int:
    sources = list_sources(include_monitors=args.todos)
    if not sources:
        print("Nenhum dispositivo encontrado via pactl.")
        return 0
    print("Microfones disponíveis (use o nome com --mic):\n")
    for src in sources:
        tag = " [monitor]" if src.is_monitor else ""
        print(f"  [{src.index}] {src.name}{tag}")
    return 0


def _cmd_deletar(args: argparse.Namespace) -> int:
    alvo = Path(args.alvo).expanduser()
    if alvo.exists() and alvo.is_dir():
        target_dir = alvo
    else:
        matches = [e for e in scan_recordings(DEFAULT_RECORDINGS_DIR) if e.name == args.alvo]
        if not matches:
            print(f"Erro: gravação '{args.alvo}' não encontrada.", file=sys.stderr)
            return 1
        target_dir = matches[0].folder

    if not args.sim:
        resp = input(f"Deletar permanentemente '{target_dir}'? [s/N]: ").strip().lower()
        if resp not in ("s", "sim", "y", "yes"):
            print("Cancelado.")
            return 0

    delete_recording(target_dir)
    print(f"✓ Gravação removida: {target_dir}")
    return 0


def _cmd_tui(args: argparse.Namespace) -> int:
    get_profile(args.perfil)
    out_dir = Path(args.pasta).expanduser() if args.pasta else DEFAULT_RECORDINGS_DIR
    return launch_tui(recordings_dir=out_dir, profile=args.perfil)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="veludo",
        description="Veludo — Estúdio de gravação e otimização de voz no terminal.",
    )
    parser.add_argument("--version", action="version", version=f"veludo {__version__}")

    sub = parser.add_subparsers(dest="command")

    # tui
    p_tui = sub.add_parser(
        "tui",
        help="Abrir interface visual interativa no terminal (padrão)",
    )
    p_tui.add_argument(
        "-p",
        "--perfil",
        default=DEFAULT_PROFILE,
        choices=list(PROFILES.keys()),
        help=f"Perfil inicial (padrão: {DEFAULT_PROFILE})",
    )
    p_tui.add_argument("--pasta", help=f"Pasta das gravações (padrão: {DEFAULT_RECORDINGS_DIR})")
    p_tui.set_defaults(func=_cmd_tui)

    # gravar
    p_rec = sub.add_parser(
        "gravar",
        aliases=["g", "rec"],
        help="Gravar voz do microfone e tratar automaticamente (padrão)",
    )
    p_rec.add_argument(
        "-p",
        "--perfil",
        default=DEFAULT_PROFILE,
        choices=list(PROFILES.keys()),
        help=f"Perfil de voz (padrão: {DEFAULT_PROFILE})",
    )
    p_rec.add_argument("-n", "--nome", help="Nome opcional para identificar a gravação")
    p_rec.add_argument("-m", "--mic", help="Nome do microfone (veja 'voz dispositivos')")
    p_rec.add_argument("-o", "--saida", help="Pasta de destino dos arquivos")
    p_rec.add_argument("-t", "--tempo", type=float, help="Duração máxima em segundos")
    p_rec.add_argument("--sem-mp3", action="store_true", help="Gerar apenas WAV")
    p_rec.add_argument("--sem-menu", action="store_true", help="Sair após processar sem abrir menu")
    p_rec.set_defaults(func=_cmd_gravar)

    # tratar
    p_fix = sub.add_parser(
        "tratar",
        aliases=["t", "fix"],
        help="Importar um áudio existente e aplicar tratamento de voz",
    )
    p_fix.add_argument("arquivo", help="Caminho do arquivo de áudio ou vídeo")
    p_fix.add_argument(
        "-p",
        "--perfil",
        default=DEFAULT_PROFILE,
        choices=list(PROFILES.keys()),
        help=f"Perfil de voz (padrão: {DEFAULT_PROFILE})",
    )
    p_fix.add_argument("-o", "--saida", help="Pasta de destino (padrão: mesma do arquivo)")
    p_fix.add_argument("--sem-mp3", action="store_true", help="Gerar apenas WAV")
    p_fix.add_argument("--sem-menu", action="store_true", help="Sair após processar sem abrir menu")
    p_fix.set_defaults(func=_cmd_tratar)

    # comparar
    p_ab = sub.add_parser(
        "comparar",
        aliases=["ab"],
        help="Comparar dois áudios (Original vs Tratado) em tempo real",
    )
    p_ab.add_argument("original", help="Caminho do áudio original")
    p_ab.add_argument("tratado", help="Caminho do áudio tratado")
    p_ab.set_defaults(func=_cmd_comparar)

    # perfis
    p_prof = sub.add_parser("perfis", help="Listar os perfis de tratamento disponíveis")
    p_prof.set_defaults(func=_cmd_perfis)

    # dispositivos
    p_dev = sub.add_parser(
        "dispositivos",
        aliases=["mics"],
        help="Listar microfones disponíveis no sistema",
    )
    p_dev.add_argument("--todos", action="store_true", help="Incluir fontes de monitor")
    p_dev.set_defaults(func=_cmd_dispositivos)

    # deletar
    p_del = sub.add_parser(
        "deletar",
        aliases=["del", "rm"],
        help="Deletar uma gravação salva pelo nome ou caminho",
    )
    p_del.add_argument("alvo", help="Nome da gravação ou caminho da pasta")
    p_del.add_argument("-s", "--sim", action="store_true", help="Confirmar sem perguntar")
    p_del.set_defaults(func=_cmd_deletar)

    return parser


def main(argv: list[str] | None = None) -> int:
    raw_args = list(sys.argv[1:] if argv is None else argv)
    parser = _build_parser()

    # Se chamado sem argumentos, abre a interface TUI
    if not raw_args:
        raw_args = ["tui"]

    args = parser.parse_args(raw_args)
    if not hasattr(args, "func"):
        parser.print_help()
        return 1

    try:
        return int(args.func(args))
    except (ValueError, FileNotFoundError, RuntimeError) as exc:
        print(f"\033[91mErro:\033[0m {exc}", file=sys.stderr)
        return 1
