"""Interface TUI interativa do Veludo usando curses."""

from dataclasses import dataclass
from datetime import datetime
import curses
from pathlib import Path
import select
import shutil
import subprocess
import time
import wave

from voz import __version__
from voz.player import _spawn_ffplay, _stop_proc
from voz.processor import ProcessResult, process_audio
from voz.profiles import DEFAULT_PROFILE, PROFILES, VoiceProfile
from voz.recorder import (
    CHANNELS,
    CHUNK_BYTES,
    SAMPLE_RATE,
    SAMPLE_WIDTH,
    AudioSource,
    _build_record_cmd,
    compute_levels_db,
    list_sources,
)
from voz.storage import (
    RecordingEntry,
    delete_recording,
    profile_entry_dir,
    scan_recordings,
)

SPARK_CHARS = " ▁▂▃▄▅▆▇█"


def _safe_addstr(win: curses.window, y: int, x: int, text: str, attr: int = 0) -> None:
    """Escreve texto sem lançar erro caso ultrapasse os limites do terminal."""
    max_y, max_x = win.getmaxyx()
    if y < 0 or y >= max_y or x >= max_x:
        return
    available = max_x - x - 1
    if available <= 0:
        return
    try:
        win.addnstr(y, x, text, available, attr)
    except curses.error:
        pass


def _draw_box(win: curses.window, y: int, x: int, h: int, w: int, title: str = "", attr: int = 0) -> None:
    max_y, max_x = win.getmaxyx()
    if h < 3 or w < 4 or y + h > max_y or x + w > max_x:
        return
    horiz = "─" * (w - 2)
    _safe_addstr(win, y, x, f"┌{horiz}┐", attr)
    for row in range(y + 1, y + h - 1):
        _safe_addstr(win, row, x, "│", attr)
        _safe_addstr(win, row, x + w - 1, "│", attr)
    _safe_addstr(win, y + h - 1, x, f"└{horiz}┘", attr)
    if title:
        _safe_addstr(win, y, x + 2, f" {title} ", attr | curses.A_BOLD)


def _spark_char(db: float) -> str:
    norm = max(0.0, min(1.0, (db + 55.0) / 55.0))
    idx = int(round(norm * (len(SPARK_CHARS) - 1)))
    return SPARK_CHARS[idx]


class VeludoTUI:
    """Aplicação TUI principal do Veludo."""

    def __init__(self, recordings_dir: Path, initial_profile: str = DEFAULT_PROFILE) -> None:
        self.recordings_dir = recordings_dir
        self.recordings_dir.mkdir(parents=True, exist_ok=True)
        self.profile_keys = list(PROFILES.keys())
        self.profile_idx = (
            self.profile_keys.index(initial_profile)
            if initial_profile in self.profile_keys
            else 0
        )
        self.sources: list[AudioSource] = list_sources(include_monitors=False)
        self.mic_idx: int = -1  # -1 = padrão do sistema
        self.entries: list[RecordingEntry] = scan_recordings(self.recordings_dir)
        self.selected_idx: int = 0
        self.status_msg: str = "Pronto. Pressione [R] para gravar ou [I] para importar um áudio."
        self.status_color: int = 2
        self.last_metrics: str = ""

    @property
    def current_profile(self) -> VoiceProfile:
        return PROFILES[self.profile_keys[self.profile_idx]]

    @property
    def current_mic_name(self) -> str | None:
        if 0 <= self.mic_idx < len(self.sources):
            return self.sources[self.mic_idx].name
        return None

    @property
    def current_mic_label(self) -> str:
        name = self.current_mic_name
        if not name:
            return "Padrão do sistema"
        return name if len(name) <= 44 else f"...{name[-41:]}"

    @property
    def selected_entry(self) -> RecordingEntry | None:
        if 0 <= self.selected_idx < len(self.entries):
            return self.entries[self.selected_idx]
        return None

    def _init_colors(self) -> None:
        curses.start_color()
        curses.use_default_colors()
        curses.init_pair(1, curses.COLOR_CYAN, -1)
        curses.init_pair(2, curses.COLOR_GREEN, -1)
        curses.init_pair(3, curses.COLOR_YELLOW, -1)
        curses.init_pair(4, curses.COLOR_RED, -1)
        curses.init_pair(5, curses.COLOR_BLACK, curses.COLOR_CYAN)
        curses.init_pair(6, curses.COLOR_WHITE, -1)

    def _render_base(
        self,
        stdscr: curses.window,
        studio_lines: list[tuple[str, int]] | None = None,
    ) -> None:
        stdscr.erase()
        max_y, max_x = stdscr.getmaxyx()

        if max_y < 18 or max_x < 60:
            _safe_addstr(stdscr, 0, 0, "Terminal muito pequeno (mínimo 60x18).", curses.color_pair(4))
            stdscr.refresh()
            return

        # Header
        header = f" VELUDO v{__version__} — Estúdio de Voz no Terminal "
        _safe_addstr(stdscr, 0, 0, header.ljust(max_x - 1), curses.color_pair(5) | curses.A_BOLD)
        _safe_addstr(
            stdscr,
            1,
            1,
            f"Mic: {self.current_mic_label}   |   Pasta: {self.recordings_dir}",
            curses.color_pair(6) | curses.A_DIM,
        )

        # Painel de Perfis (linhas 2..7)
        _draw_box(stdscr, 2, 0, 6, max_x - 1, "Perfis de Voz [1-4]", curses.color_pair(1))
        col_w = max(14, (max_x - 5) // len(self.profile_keys))
        for idx, key in enumerate(self.profile_keys):
            p = PROFILES[key]
            px = 2 + idx * col_w
            is_active = idx == self.profile_idx
            attr = (curses.color_pair(5) | curses.A_BOLD) if is_active else curses.color_pair(6)
            _safe_addstr(stdscr, 3, px, f" [{idx + 1}] {key.upper()} ", attr)
            _safe_addstr(stdscr, 4, px, f" {p.target_lufs:.0f} LUFS", curses.color_pair(2 if is_active else 6))
        _safe_addstr(
            stdscr,
            6,
            2,
            f"Ativo: {self.current_profile.label} — {self.current_profile.description}",
            curses.color_pair(1),
        )

        # Painel Estúdio (linhas 8..14)
        _draw_box(stdscr, 8, 0, 7, max_x - 1, "Estúdio / Medidor", curses.color_pair(1))
        if studio_lines:
            for i, (text, attr) in enumerate(studio_lines[:5]):
                _safe_addstr(stdscr, 9 + i, 2, text, attr)
        else:
            _safe_addstr(stdscr, 9, 2, self.status_msg, curses.color_pair(self.status_color) | curses.A_BOLD)
            if self.last_metrics:
                _safe_addstr(stdscr, 10, 2, self.last_metrics, curses.color_pair(2))
            entry = self.selected_entry
            if entry:
                mp3_tag = "WAV + MP3" if entry.treated_mp3 else "WAV"
                _safe_addstr(
                    stdscr,
                    12,
                    2,
                    f"Selecionado: {entry.name} ({entry.duration_sec:.1f}s | {mp3_tag})",
                    curses.color_pair(6),
                )
                _safe_addstr(
                    stdscr,
                    13,
                    2,
                    f"Arquivos em: {entry.folder}",
                    curses.color_pair(6) | curses.A_DIM,
                )

        # Painel de Gravações (linhas 15 .. max_y - 3)
        list_h = max(5, max_y - 17)
        _draw_box(stdscr, 15, 0, list_h, max_x - 1, "Gravações Recentes [↑/↓]", curses.color_pair(1))
        visible = max(1, list_h - 2)
        start_idx = max(0, self.selected_idx - visible + 1)
        if not self.entries:
            _safe_addstr(
                stdscr,
                16,
                2,
                "Nenhuma gravação ainda. Pressione [R] para gravar ou [I] para importar.",
                curses.color_pair(6) | curses.A_DIM,
            )
        else:
            for row_i, entry in enumerate(self.entries[start_idx : start_idx + visible]):
                real_idx = start_idx + row_i
                is_sel = real_idx == self.selected_idx
                prefix = "▶ " if is_sel else "  "
                status = "✓ tratado" if entry.treated_wav.exists() else "original"
                prof_tag = f"[{entry.profile_name}]"
                line = f"{prefix}{entry.name:<28} {prof_tag:<10} {entry.duration_sec:5.1f}s  {status}"
                attr = (curses.color_pair(5) | curses.A_BOLD) if is_sel else curses.color_pair(6)
                _safe_addstr(stdscr, 16 + row_i, 2, line, attr)

        # Footer
        footer = (
            " [R] Gravar  [I] Importar  [A] Orig  [B] Trat  "
            "[C] A/B  [P] Perfil  [D] Deletar  [M] Mic  [Q] Sair "
        )
        _safe_addstr(stdscr, max_y - 1, 0, footer.ljust(max_x - 1), curses.color_pair(5))
        stdscr.refresh()

    def _prompt_input(self, stdscr: curses.window, prompt: str) -> str | None:
        max_y, max_x = stdscr.getmaxyx()
        curses.echo()
        curses.curs_set(1)
        stdscr.nodelay(False)
        _safe_addstr(stdscr, max_y - 2, 0, " " * (max_x - 1), 0)
        _safe_addstr(stdscr, max_y - 2, 1, prompt, curses.color_pair(3) | curses.A_BOLD)
        stdscr.refresh()
        try:
            raw = stdscr.getstr(max_y - 2, min(max_x - 2, len(prompt) + 1), 240)
            val = raw.decode("utf-8", errors="replace").strip()
            return val.strip("'\"") if val else None
        except (curses.error, KeyboardInterrupt):
            return None
        finally:
            curses.noecho()
            curses.curs_set(0)

    def _process_and_store(self, stdscr: curses.window, input_path: Path, folder: Path, is_import: bool = False) -> None:
        profile = self.current_profile
        self._render_base(
            stdscr,
            studio_lines=[
                (f"Processando com perfil '{profile.label}' (FFmpeg 2-pass loudnorm)...", curses.color_pair(3) | curses.A_BOLD),
                ("Aguarde alguns instantes...", curses.color_pair(6)),
            ],
        )

        target_orig = folder / f"original{input_path.suffix.lower() or '.wav'}"
        if is_import and input_path.resolve() != target_orig.resolve():
            folder.mkdir(parents=True, exist_ok=True)
            shutil.copy2(input_path, target_orig)
        else:
            target_orig = input_path

        treated_wav = folder / "tratado.wav"
        treated_mp3 = folder / "tratado.mp3"

        res: ProcessResult = process_audio(
            input_path=target_orig,
            output_wav=treated_wav,
            profile=profile,
            output_mp3=treated_mp3,
        )
        self.entries = scan_recordings(self.recordings_dir)
        for i, e in enumerate(self.entries):
            if e.folder == folder:
                self.selected_idx = i
                break

        self.status_msg = f"✓ Pronto! Perfil '{profile.label}' aplicado."
        self.status_color = 2
        if res.input_lufs is not None and res.output_lufs is not None:
            tp = f" | Pico: {res.output_tp:.1f} dBTP" if res.output_tp is not None else ""
            self.last_metrics = f"Volume: {res.input_lufs:.1f} LUFS → {res.output_lufs:.1f} LUFS{tp}"
        else:
            self.last_metrics = ""

    def _do_record(self, stdscr: curses.window) -> None:
        timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        folder = profile_entry_dir(self.recordings_dir, self.current_profile.name, timestamp)
        folder.mkdir(parents=True, exist_ok=True)
        orig_wav = folder / "original.wav"

        cmd = _build_record_cmd(self.current_mic_name)
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        assert proc.stdout is not None

        stdscr.nodelay(True)
        total_frames = 0
        history: list[str] = []
        max_peak = -96.0

        try:
            with wave.open(str(orig_wav), "wb") as wf:
                wf.setnchannels(CHANNELS)
                wf.setsampwidth(SAMPLE_WIDTH)
                wf.setframerate(SAMPLE_RATE)

                while True:
                    ch = stdscr.getch()
                    if ch in (ord(" "), ord("\n"), ord("\r"), ord("r"), ord("R"), ord("q"), ord("Q"), 27):
                        break

                    ready, _, _ = select.select([proc.stdout.fileno()], [], [], 0.05)
                    if proc.stdout.fileno() in ready:
                        chunk = proc.stdout.read(CHUNK_BYTES)
                        if not chunk:
                            break
                        usable = len(chunk) - (len(chunk) % SAMPLE_WIDTH)
                        if usable <= 0:
                            continue
                        pcm = chunk[:usable]
                        wf.writeframes(pcm)
                        total_frames += usable // (CHANNELS * SAMPLE_WIDTH)

                        rms_db, peak_db = compute_levels_db(pcm)
                        if peak_db > max_peak:
                            max_peak = peak_db

                        history.append(_spark_char(rms_db))
                        if len(history) > 42:
                            history.pop(0)

                        elapsed = total_frames / SAMPLE_RATE
                        mins, secs = divmod(elapsed, 60.0)
                        bar_w = 28
                        filled = int(round(max(0.0, min(1.0, (rms_db + 60.0) / 60.0)) * bar_w))
                        bar = "█" * filled + "░" * (bar_w - filled)
                        vu_color = 4 if peak_db >= -1.5 else (3 if rms_db >= -12.0 else 2)
                        clip = "  [CLIP!]" if peak_db >= -1.5 else ""

                        self._render_base(
                            stdscr,
                            studio_lines=[
                                (f"● GRAVANDO  {int(mins):02d}:{secs:04.1f}   (SPACE ou ENTER para parar)", curses.color_pair(4) | curses.A_BOLD),
                                (f"Nível: [{bar}] {rms_db:5.1f} dB{clip}", curses.color_pair(vu_color) | curses.A_BOLD),
                                (f"Onda:  {''.join(history)}", curses.color_pair(1)),
                                (f"Pico máximo: {max_peak:5.1f} dB", curses.color_pair(6)),
                            ],
                        )
        finally:
            stdscr.nodelay(False)
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()

        if total_frames == 0:
            shutil.rmtree(folder, ignore_errors=True)
            self.status_msg = "Nenhum áudio capturado. Verifique o microfone."
            self.status_color = 4
            return

        self._process_and_store(stdscr, orig_wav, folder, is_import=False)

    def _do_play(self, stdscr: curses.window, start_mode: str, allow_ab: bool) -> None:
        entry = self.selected_entry
        if not entry:
            self.status_msg = "Selecione uma gravação primeiro."
            self.status_color = 3
            return
        if start_mode == "B" and not entry.treated_wav.exists():
            self.status_msg = "Este item ainda não foi tratado. Pressione [P] para tratar."
            self.status_color = 3
            return

        mode = start_mode
        offset = 0.0
        seg_start = time.monotonic()
        target = entry.original_path if mode == "A" else entry.treated_wav
        proc = _spawn_ffplay(target, offset)
        stdscr.nodelay(True)

        try:
            while proc.poll() is None:
                pos = offset + (time.monotonic() - seg_start)
                tag = "[A] ORIGINAL" if mode == "A" else "[B] TRATADO"
                color = curses.color_pair(3 if mode == "A" else 2) | curses.A_BOLD
                hint = "[SPACE] Alternar A<->B  [R] Reiniciar  [Q/ENTER] Parar" if allow_ab else "[Q/ENTER] Parar"

                self._render_base(
                    stdscr,
                    studio_lines=[
                        (f"▶ REPRODUZINDO {tag}   ({pos:5.1f}s / {entry.duration_sec:5.1f}s)", color),
                        (f"Arquivo: {target.name}", curses.color_pair(6)),
                        (hint, curses.color_pair(1)),
                    ],
                )

                ch = stdscr.getch()
                if ch in (ord("\n"), ord("\r"), ord("q"), ord("Q"), 27):
                    break
                if allow_ab and ch in (ord(" "), ord("a"), ord("A"), ord("b"), ord("B"), ord("r"), ord("R")):
                    new_mode = mode
                    new_offset = pos
                    if ch == ord(" "):
                        new_mode = "A" if mode == "B" else "B"
                    elif ch in (ord("a"), ord("A")):
                        new_mode = "A"
                    elif ch in (ord("b"), ord("B")):
                        new_mode = "B"
                    elif ch in (ord("r"), ord("R")):
                        new_offset = 0.0

                    if new_mode == "B" and not entry.treated_wav.exists():
                        continue
                    _stop_proc(proc)
                    mode = new_mode
                    offset = new_offset
                    seg_start = time.monotonic()
                    target = entry.original_path if mode == "A" else entry.treated_wav
                    proc = _spawn_ffplay(target, offset)
                time.sleep(0.05)
        finally:
            stdscr.nodelay(False)
            _stop_proc(proc)

    def _run_loop(self, stdscr: curses.window) -> int:
        curses.curs_set(0)
        self._init_colors()
        stdscr.keypad(True)

        while True:
            self._render_base(stdscr)
            ch = stdscr.getch()

            if ch in (ord("q"), ord("Q"), 27):
                return 0
            if ch in (curses.KEY_UP, ord("k")):
                if self.selected_idx > 0:
                    self.selected_idx -= 1
            elif ch in (curses.KEY_DOWN, ord("j")):
                if self.selected_idx < len(self.entries) - 1:
                    self.selected_idx += 1
            elif ch in (ord("1"), ord("2"), ord("3"), ord("4")):
                self.profile_idx = ch - ord("1")
                self.status_msg = f"Perfil selecionado: {self.current_profile.label}"
                self.status_color = 1
            elif ch in (ord("m"), ord("M")):
                self.sources = list_sources(include_monitors=False)
                if not self.sources:
                    self.mic_idx = -1
                    self.status_msg = "Nenhum microfone extra detectado (usando padrão)."
                    self.status_color = 3
                else:
                    self.mic_idx = -1 if self.mic_idx + 1 >= len(self.sources) else self.mic_idx + 1
                    self.status_msg = f"Microfone: {self.current_mic_label}"
                    self.status_color = 1
            elif ch in (ord("r"), ord("R")):
                try:
                    self._do_record(stdscr)
                except Exception as exc:  # noqa: BLE001
                    self.status_msg = f"Erro na gravação: {exc}"
                    self.status_color = 4
            elif ch in (ord("i"), ord("I")):
                raw_path = self._prompt_input(stdscr, "Caminho do áudio para importar: ")
                if raw_path:
                    src_path = Path(raw_path).expanduser()
                    if not src_path.exists():
                        self.status_msg = f"Arquivo não encontrado: {src_path}"
                        self.status_color = 4
                    else:
                        ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
                        folder = profile_entry_dir(
                            self.recordings_dir,
                            self.current_profile.name,
                            f"{ts}_{src_path.stem[:24]}",
                        )
                        try:
                            self._process_and_store(stdscr, src_path, folder, is_import=True)
                        except Exception as exc:  # noqa: BLE001
                            self.status_msg = f"Erro ao importar: {exc}"
                            self.status_color = 4
            elif ch in (ord("p"), ord("P")):
                entry = self.selected_entry
                if not entry:
                    self.status_msg = "Selecione uma gravação para reaplicar o perfil."
                    self.status_color = 3
                else:
                    target_folder = profile_entry_dir(
                        self.recordings_dir, self.current_profile.name, entry.name
                    )
                    try:
                        move_orig = entry.original_path
                        if target_folder.resolve() != entry.folder.resolve():
                            target_folder.mkdir(parents=True, exist_ok=True)
                            new_orig = target_folder / entry.original_path.name
                            shutil.copy2(entry.original_path, new_orig)
                            move_orig = new_orig
                        self._process_and_store(stdscr, move_orig, target_folder, is_import=False)
                    except Exception as exc:  # noqa: BLE001
                        self.status_msg = f"Erro ao reprocessar: {exc}"
                        self.status_color = 4
            elif ch in (ord("d"), ord("D"), curses.KEY_DC):
                entry = self.selected_entry
                if not entry:
                    self.status_msg = "Selecione uma gravação para deletar."
                    self.status_color = 3
                else:
                    confirm = self._prompt_input(
                        stdscr, f"Deletar '{entry.name}' ({entry.profile_name})? [s/N]: "
                    )
                    if confirm and confirm.lower() in ("s", "sim", "y", "yes"):
                        try:
                            delete_recording(entry.folder)
                            self.entries = scan_recordings(self.recordings_dir)
                            if self.selected_idx >= len(self.entries):
                                self.selected_idx = max(0, len(self.entries) - 1)
                            self.last_metrics = ""
                            self.status_msg = f"✓ Gravação '{entry.name}' deletada."
                            self.status_color = 2
                        except Exception as exc:  # noqa: BLE001
                            self.status_msg = f"Erro ao deletar: {exc}"
                            self.status_color = 4
                    else:
                        self.status_msg = "Exclusão cancelada."
                        self.status_color = 3
            elif ch in (ord("a"), ord("A")):
                self._do_play(stdscr, "A", allow_ab=False)
            elif ch in (ord("b"), ord("B")):
                self._do_play(stdscr, "B", allow_ab=False)
            elif ch in (ord("c"), ord("C")):
                self._do_play(stdscr, "B", allow_ab=True)

    def run(self) -> int:
        return curses.wrapper(self._run_loop)


def launch_tui(recordings_dir: Path, profile: str = DEFAULT_PROFILE) -> int:
    """Inicia a interface TUI do Veludo."""
    app = VeludoTUI(recordings_dir=recordings_dir, initial_profile=profile)
    return app.run()
