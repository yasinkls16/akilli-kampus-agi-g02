"""package_zip.py birim testleri: sır dışlama, zorunlu dosya kontrolü, çalıştırma izni ve CRC doğrulaması."""
import stat
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import package_zip  # noqa: E402


def write(path, content=b"ok"):
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, str):
        path.write_text(content, encoding="utf-8")
    else:
        path.write_bytes(content)


class PackageZipTest(unittest.TestCase):
    def make_fake_repo(self, base):
        # Zorunlu dosyalar
        for rel in package_zip.ESSENTIAL_ENTRIES:
            write(base / rel, "#!/usr/bin/env bash\necho ok\n" if rel.endswith(".sh") else "data\n")
        write(base / ".env.example", "GROUP_ID=gXX\n")
        write(base / "docs/architecture.md", "# mimari\n")
        write(base / "evidence/versions.txt", "docker 29\n")
        write(base / "results/summary/summary.json", "{}\n")
        write(base / "rapor.pdf", b"%PDF-1.7\nfake\n")

        # Yasaklı / sızmaması gereken dosyalar
        write(base / ".env", "GROUP_ID=g02\n")
        write(base / "runtime/secrets/sensor1.pw", "secret\n")
        write(base / "config/mosquitto/leak.key", "PRIVATE KEY\n")
        write(base / "config/mosquitto/passwd", "user:hash\n")
        write(base / "evidence/pcap/tls.keylog", "CLIENT_RANDOM ...\n")
        write(base / "scripts/__pycache__/foo.pyc", b"\x00\x01")
        write(base / "docs/hipotezler.md", "yerel belge\n")
        write(base / "docs/sensor-senaryosu.md", "yerel belge\n")
        write(base / "results/raw/mqtt_messages.csv", "live,row\n")

    def test_excludes_all_secrets_and_preserves_sh_exec_bit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            out_zip = Path(tmp) / "dist" / "teslim.zip"
            self.make_fake_repo(root)

            res = package_zip.build_archive(root, out_zip, prefix="akilli-kampus-agi-g02")
            self.assertTrue(out_zip.exists())
            self.assertTrue(Path(res["sha256_path"]).exists())

            with zipfile.ZipFile(out_zip, "r") as zf:
                names = set(zf.namelist())
                self.assertIn("akilli-kampus-agi-g02/.env.example", names)
                self.assertIn("akilli-kampus-agi-g02/rapor.pdf", names)
                self.assertIn("akilli-kampus-agi-g02/scripts/up.sh", names)
                # Sır ve yasaklı dosyalar kesinlikle yok
                for forbidden in (
                    ".env", "runtime/secrets/sensor1.pw", "config/mosquitto/leak.key",
                    "config/mosquitto/passwd", "evidence/pcap/tls.keylog",
                    "scripts/__pycache__/foo.pyc", "docs/hipotezler.md",
                    "docs/sensor-senaryosu.md", "results/raw/mqtt_messages.csv",
                ):
                    self.assertNotIn(f"akilli-kampus-agi-g02/{forbidden}", names)
                # .sh dosyaları 0755 çalıştırma iznine sahip
                info = zf.getinfo("akilli-kampus-agi-g02/scripts/up.sh")
                mode = stat.S_IMODE(info.external_attr >> 16)
                self.assertEqual(mode, 0o755)

    def test_missing_pdf_fails_unless_allowed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            out_zip = Path(tmp) / "dist" / "teslim.zip"
            self.make_fake_repo(root)
            (root / "rapor.pdf").unlink()

            with self.assertRaises(FileNotFoundError):
                package_zip.build_archive(root, out_zip, prefix="akilli-kampus-agi-g02")
            self.assertFalse(out_zip.exists())

            res = package_zip.build_archive(
                root, out_zip, prefix="akilli-kampus-agi-g02", allow_missing_pdf=True
            )
            self.assertTrue(out_zip.exists())
            self.assertGreater(res["files"], 5)

    def test_verify_archive_catches_leaked_secret(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad_zip = Path(tmp) / "bad.zip"
            with zipfile.ZipFile(bad_zip, "w") as zf:
                for rel in package_zip.ESSENTIAL_ENTRIES:
                    zf.writestr(f"pkg/{rel}", "ok")
                zf.writestr("pkg/rapor.pdf", "%PDF-1.7")
                zf.writestr("pkg/runtime/secrets/s.pw", "secret")
            errors = package_zip.verify_archive(bad_zip, "pkg", require_pdf=True)
            self.assertTrue(any("sızmış" in e for e in errors))


if __name__ == "__main__":
    unittest.main()
