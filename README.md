# `veludo` — Estúdio de Voz no Terminal

Aplicativo TUI e CLI conciso e poderoso para gravar voz e deixá-la com qualidade de estúdio usando **PipeWire/PulseAudio** + **FFmpeg**, sem a complexidade de dezenas de menus.

## Recursos

- **Interface TUI interativa** (`veludo`):
  - Medidor de nível em tempo real (`dBFS`) + forma de onda ao vivo + alerta de clipping.
  - Seleção rápida de perfis (`1-4`), troca de microfone (`M`) e histórico de gravações (`↑/↓`).
  - Importação de arquivos (`I`) e reaplicação de perfis (`P`).
  - Comparação A/B instantânea (`C` + `SPACE` para alternar Original ↔ Tratado).
- **4 perfis prontos**:
  - `podcast` *(padrão)*: voz encorpada, quente e presente (`-16 LUFS`).
  - `youtube`: mais brilho, clareza e impacto (`-14 LUFS`).
  - `reuniao`: foco em inteligibilidade e redução de ruído (`-18 LUFS`).
  - `natural`: limpeza leve preservando o timbre original (`-16 LUFS`).
- **Exportação pronta para publicar**: gera `WAV` (48 kHz mono 16-bit) e `MP3` (`192k`) organizados por perfil em `~/Músicas/veludo/<perfil>/`.
- **Exclusão rápida**: delete gravações indesejadas direto na TUI (`[D]` / `Delete`) ou via CLI (`veludo deletar`).

## Uso rápido

```bash
# Abrir a interface TUI (de qualquer pasta, via comando global)
veludo

# Atalhos na TUI:
#   [R] Gravar (SPACE/ENTER para parar)   [I] Importar áudio
#   [A] Ouvir Original   [B] Ouvir Tratado   [C] Comparar A/B (SPACE alterna)
#   [1-4] Escolher perfil   [P] Reaplicar perfil   [D] Deletar   [M] Trocar mic   [Q] Sair

# Uso direto via CLI:
veludo gravar --nome intro --perfil youtube
veludo tratar minha_gravacao.m4a --perfil podcast
veludo comparar original.wav tratado.wav
veludo deletar 2026-12-18_12-00-00
veludo perfis
veludo dispositivos
```

## Requisitos do sistema

- Python 3.10+ (com `curses`)
- `ffmpeg` e `ffplay`
- `parec` (ou `pw-record`) e `pactl`
