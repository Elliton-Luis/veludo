"""Testes automatizados para o pacote voz."""

from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from voz.cli import main  # noqa: E402
from voz.processor import process_audio  # noqa: E402
from voz.profiles import PROFILES, get_profile  # noqa: E402
from voz.recorder import compute_levels_db  # noqa: E402
from voz.storage import delete_recording, get_music_dir, profile_entry_dir, scan_recordings  # noqa: E402
from voz.tui import VeludoTUI, _spark_char  # noqa: E402


class TestVoz(unittest.TestCase):
    def test_profiles_exist_and_build_chains(self) -> None:
        for name in ("podcast", "youtube", "reuniao", "natural"):
            profile = get_profile(name)
            chain = profile.build_filter_chain()
            self.assertIn("highpass=", chain)
            self.assertIn("afftdn=", chain)
        with self.assertRaises(ValueError):
            get_profile("inexistente")

    def test_compute_levels_db_silence_and_signal(self) -> None:
        silence = b"\x00\x00" * 100
        rms_db, peak_db = compute_levels_db(silence)
        self.assertEqual(rms_db, -96.0)
        self.assertEqual(peak_db, -96.0)

        # Onda quadrada simples de metade da escala (~16384)
        sample = (16384).to_bytes(2, "little", signed=True)
        rms_db, peak_db = compute_levels_db(sample * 100)
        self.assertAlmostEqual(rms_db, -6.02, delta=0.1)
        self.assertAlmostEqual(peak_db, -6.02, delta=0.1)

    def test_process_audio_all_profiles_end_to_end(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            raw_wav = tmp_path / "sample.wav"

            # Gera um sinal sintético de 2s parecido com voz (220Hz + ruído leve)
            gen = subprocess.run(
                [
                    "ffmpeg",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-y",
                    "-f",
                    "lavfi",
                    "-i",
                    "sine=frequency=220:duration=2,volume=-18dB",
                    "-ar",
                    "48000",
                    "-ac",
                    "1",
                    str(raw_wav),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(gen.returncode, 0, gen.stderr)

            for name, profile in PROFILES.items():
                out_wav = tmp_path / f"out_{name}.wav"
                out_mp3 = tmp_path / f"out_{name}.mp3"
                res = process_audio(raw_wav, out_wav, profile, output_mp3=out_mp3)
                self.assertTrue(res.wav_path.exists())
                self.assertGreater(res.wav_path.stat().st_size, 1000)
                self.assertIsNotNone(res.mp3_path)
                self.assertTrue(res.mp3_path.exists())
                self.assertGreater(res.mp3_path.stat().st_size, 1000)
                self.assertIsNotNone(res.output_lufs)
                self.assertAlmostEqual(res.output_lufs, profile.target_lufs, delta=1.5)

    def test_cli_tratar_and_perfis(self) -> None:
        self.assertEqual(main(["perfis"]), 0)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            in_wav = tmp_path / "voz_teste.wav"
            subprocess.run(
                [
                    "ffmpeg",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-y",
                    "-f",
                    "lavfi",
                    "-i",
                    "sine=frequency=180:duration=1.5,volume=-20dB",
                    str(in_wav),
                ],
                check=True,
            )
            rc = main(["tratar", str(in_wav), "-p", "podcast", "-o", str(tmp_path), "--sem-menu"])
            self.assertEqual(rc, 0)
            self.assertTrue((tmp_path / "tratado.wav").exists())
            self.assertTrue((tmp_path / "tratado.mp3").exists())

    def test_storage_profile_folders_and_delete(self) -> None:
        self.assertTrue(str(get_music_dir()).endswith(("Músicas", "Music")))
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            rec_dir = profile_entry_dir(tmp_path, "youtube", "2026-12-18_12-00-00")
            rec_dir.mkdir(parents=True)
            (rec_dir / "original.wav").write_bytes(b"")
            (rec_dir / "tratado.wav").write_bytes(b"")

            entries = scan_recordings(tmp_path)
            self.assertEqual(len(entries), 1)
            self.assertEqual(entries[0].name, "2026-12-18_12-00-00")
            self.assertEqual(entries[0].profile_name, "youtube")

            tui = VeludoTUI(recordings_dir=tmp_path, initial_profile="youtube")
            self.assertEqual(tui.current_profile.name, "youtube")
            self.assertEqual(len(tui.entries), 1)
            self.assertEqual(_spark_char(-96.0), " ")

            delete_recording(rec_dir)
            self.assertEqual(scan_recordings(tmp_path), [])


if __name__ == "__main__":
    unittest.main()
