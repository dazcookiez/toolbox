"""Tests 5.0.7 : paquets RetailForce telecharges, choix des dernieres versions,
journal d'audit dans vega.dos\\V6.

Portables : un faux module winreg est injecte pour importer vega_backend hors
Windows. Lance : python -m pytest tests/test_retailforce_downloads.py
ou python tests/test_retailforce_downloads.py
"""
import io
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

sys.modules.setdefault("winreg", types.ModuleType("winreg"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from vega_backend import audit, downloads, migration, retailforce  # noqa: E402


class _Logger:
    def info(self, *_a):
        pass

    warn = error = info


# Index Apache tel que servi par telechargement.quatuhore.fr (22/12/2026).
RF_INDEX = b"""<html><body><pre>
<a href="?C=N;O=D">Name</a> <a href="/VEGA6/">Parent Directory</a>
<a href="MAJ_RF_1.12.zip">MAJ_RF_1.12.zip</a> 2026-12-22 10:22 83M
<a href="OLD/">OLD/</a> 2026-12-22 10:22 -
</pre></body></html>"""

PROD_INDEX = b"""<html><body><pre>
<a href="/VEGA6/">Parent Directory</a>
<a href="20261105-PkgV6ProdF.zip">20261105-PkgV6ProdF.zip</a>
<a href="20261218-PkgV6ProdF.zip">20261218-PkgV6ProdF.zip</a>
<a href="20261126-PkgV6ProdF.zip">20261126-PkgV6ProdF.zip</a>
<a href="BETA/">BETA/</a> <a href="OLD/">OLD/</a>
</pre></body></html>"""


def _fake_urlopen(request, timeout=None):
    url = request.full_url
    if url.endswith("/RF/"):
        return io.BytesIO(RF_INDEX)
    if url.endswith("/PROD/"):
        return io.BytesIO(PROD_INDEX)
    raise OSError(f"unexpected url {url}")


class RfVersionTests(unittest.TestCase):
    def test_versions(self):
        self.assertEqual(retailforce.rf_package_version("MAJ_RF_1.12.zip"), (1, 12))
        self.assertEqual(retailforce.rf_package_version("MAJ_RF_1.11.23"), (1, 11, 23))
        self.assertIsNone(retailforce.rf_package_version("OLD"))
        self.assertIsNone(retailforce.rf_package_version("SetupFiscalWebservice.x64.msi"))
        # 1.12 doit passer devant 1.11.23 (un tri texte se tromperait sur 1.9 / 1.12).
        self.assertGreater((1, 12), (1, 11, 23))


class FindPackageTests(unittest.TestCase):
    def test_none_when_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(retailforce.find_rf_package(tmp))
            self.assertIsNone(retailforce.find_rf_package(""))

    def test_picks_newest_folder_and_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            v6 = Path(tmp) / "vega.dos" / "V6"
            old = v6 / "MAJ_RF_1.11.23"
            new = v6 / "MAJ_RF_1.12"
            for folder in (old, new, v6 / "V6_Exe"):
                folder.mkdir(parents=True)
            (old / "SetupFiscalWebservice.x64.1.11.23.8686.msi").write_bytes(b"x")
            (new / "SetupFiscalWebservice.x64.1.12.0.8696.msi").write_bytes(b"x")
            (new / "UpdateAuto-RetailForceClient.exe").write_bytes(b"x")
            package = retailforce.find_rf_package(tmp)
            self.assertEqual(package["version"], "1.12")
            self.assertEqual(package["folder"], new)
            self.assertEqual(package["msi"].name, "SetupFiscalWebservice.x64.1.12.0.8696.msi")
            self.assertEqual(package["updater"].name, "UpdateAuto-RetailForceClient.exe")

    def test_launch_without_package_explains(self):
        manager = retailforce.RetailForceManager(_Logger())
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(retailforce.OperationError) as ctx:
                manager.launch_installer(tmp)
            self.assertIn("Téléchargement", str(ctx.exception))


class SwaggerAndCopyTests(unittest.TestCase):
    def test_swagger_version_preferred(self):
        manager = retailforce.RetailForceManager(_Logger())
        body = b'{"openapi": "3.0.4", "info": {"title": "RetailForce Fiscalisation Service", "version": "1.12.0.8696"}}'
        with mock.patch.object(retailforce, "urlopen", lambda *_a, **_k: io.BytesIO(body)):
            self.assertEqual(manager.installed_version(), "1.12.0.8696")

    def test_registry_fallback_when_service_down(self):
        manager = retailforce.RetailForceManager(_Logger())

        def down(*_a, **_k):
            raise OSError("refused")

        with mock.patch.object(retailforce, "urlopen", down), \
                mock.patch.object(manager, "detect_installed", return_value={"version": "1.12.8696"}):
            self.assertEqual(manager.installed_version(), "1.12.8696")
        with mock.patch.object(retailforce, "urlopen", down), \
                mock.patch.object(manager, "detect_installed", return_value=None):
            self.assertIsNone(manager.installed_version())

    def test_local_copy(self):
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as tmpdir:
            src = Path(tmp) / "MAJ_RF_1.12"
            src.mkdir()
            (src / "UpdateAuto-RetailForceClient.exe").write_bytes(b"e")
            with mock.patch.object(retailforce.tempfile, "gettempdir", return_value=tmpdir):
                first = retailforce.local_copy(src)
                second = retailforce.local_copy(src)  # remplace la copie precedente
            self.assertEqual(first, second)
            self.assertEqual(first, Path(tmpdir) / "VegaToolbox" / "MAJ_RF_1.12")
            self.assertTrue((first / "UpdateAuto-RetailForceClient.exe").is_file())


class LocalShareTests(unittest.TestCase):
    SHARES = {"vegacs": "C:\\VEGACS", "users": "C:\\Users"}
    NAMES = {"INFOMICROC", "infomicroc.local", "localhost"}

    def test_split_unc(self):
        self.assertEqual(
            retailforce.split_unc("\\\\Infomicroc\\vegacs\\BDD\\MAIN"),
            ("Infomicroc", "vegacs", "BDD\\MAIN"),
        )
        self.assertIsNone(retailforce.split_unc("C:\\VEGACS\\BDD"))
        self.assertIsNone(retailforce.split_unc("\\\\?\\C:\\VEGACS"))

    def test_share_on_this_pc_maps_to_local_folder(self):
        local = retailforce.local_share_target(
            "\\\\Infomicroc\\VEGACS\\BDD\\Claude DEDGE V5\\vega.dos\\V6\\MAJ_RF_1.12",
            self.NAMES, self.SHARES,
        )
        self.assertEqual(
            str(local).replace("/", "\\"),
            "C:\\VEGACS\\BDD\\Claude DEDGE V5\\vega.dos\\V6\\MAJ_RF_1.12",
        )

    def test_other_pc_or_unknown_share(self):
        self.assertIsNone(retailforce.local_share_target("\\\\SERVEUR2\\vegacs\\BDD", self.NAMES, self.SHARES))
        self.assertIsNone(retailforce.local_share_target("\\\\infomicroc\\autre\\BDD", self.NAMES, self.SHARES))
        self.assertIsNone(retailforce.local_share_target("C:\\VEGACS\\BDD", self.NAMES, self.SHARES))

    def test_local_folder_left_as_is(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(retailforce.resolve_local_folder(tmp), (Path(tmp), True))


class ConfigBackupTests(unittest.TestCase):
    def test_backup_before_uninstall_never_overwrites(self):
        import datetime

        with tempfile.TemporaryDirectory() as tmp:
            pf = Path(tmp) / "Program Files" / "RetailForce"
            config = pf / "Fiscal Webservice" / "Config"
            config.mkdir(parents=True)
            (config / "fiscalService.config.json").write_text("{}")
            base = Path(tmp) / "MAIN"
            (base / "vega.dos").mkdir(parents=True)
            now = datetime.datetime(2026, 12, 22, 12, 0, 0)
            with mock.patch.object(retailforce, "RETAILFORCE_LEFTOVER_PATHS", [pf, Path(tmp) / "absent"]):
                first = retailforce.backup_config(base, now=now)
                second = retailforce.backup_config(base, now=now)
            self.assertEqual(first.name, "RetailForce_Config_20261222_120000")
            self.assertEqual(second.name, "RetailForce_Config_20261222_120000_2")
            copies = list(first.rglob("fiscalService.config.json"))
            self.assertEqual(len(copies), 1)
            self.assertEqual(copies[0].parent.name, "Config")

    def test_backup_failure_stops(self):
        with tempfile.TemporaryDirectory() as tmp:
            pf = Path(tmp) / "RetailForce"
            (pf / "Fiscal Webservice" / "Config").mkdir(parents=True)
            with mock.patch.object(retailforce, "RETAILFORCE_LEFTOVER_PATHS", [pf]):
                with self.assertRaises(retailforce.OperationError):
                    retailforce.backup_config(Path(tmp) / "MAIN_sans_vega_dos")

    def test_nothing_to_back_up(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(retailforce, "RETAILFORCE_LEFTOVER_PATHS", [Path(tmp) / "absent"]):
                self.assertIsNone(retailforce.backup_config(tmp))

    def test_uninstall_stops_when_backup_fails(self):
        manager = retailforce.RetailForceManager(_Logger())
        with mock.patch.object(retailforce, "is_admin", return_value=True), \
                mock.patch.object(retailforce, "backup_config", side_effect=retailforce.OperationError("x")), \
                mock.patch.object(manager, "_msi_uninstall") as msi, \
                mock.patch.object(retailforce.shutil, "rmtree") as rmtree:
            with self.assertRaises(retailforce.OperationError):
                manager.uninstall("C:/base")
        msi.assert_not_called()
        rmtree.assert_not_called()


class LatestItemsTests(unittest.TestCase):
    def test_latest_v6_and_rf(self):
        manager = downloads.DownloadManager(_Logger())
        with mock.patch.object(downloads, "urlopen", _fake_urlopen):
            latest = manager.latest_items()
            rf_only = manager.latest_items(include_v6=False)
        self.assertEqual([i["filename"] for i in latest], ["20261218-PkgV6ProdF.zip", "MAJ_RF_1.12.zip"])
        self.assertEqual(latest[1]["group"], "RetailForce")
        self.assertEqual(latest[1]["url"], "https://telechargement.quatuhore.fr/VEGA6/RF/MAJ_RF_1.12.zip")
        self.assertEqual([i["filename"] for i in rf_only], ["MAJ_RF_1.12.zip"])

    def test_rf_zip_is_extracted_into_v6(self):
        import zipfile

        manager = downloads.DownloadManager(_Logger())
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / "MAJ_RF_1.12.zip"
            with zipfile.ZipFile(archive, "w") as zf:
                zf.writestr("MAJ_RF_1.12/SetupFiscalWebservice.x64.1.12.0.8696.msi", b"m")
                zf.writestr("MAJ_RF_1.12/UpdateAuto-RetailForceClient.exe", b"e")
            base = Path(tmp) / "MAIN"
            base.mkdir()
            result = [{"group": "RetailForce", "target_path": str(archive)}]
            manager.extract_vega6_packages(result, base)
            package = retailforce.find_rf_package(base)
            self.assertIsNotNone(package)
            self.assertEqual(package["version"], "1.12")


class StartupBaseTests(unittest.TestCase):
    def _base(self, bdd, name):
        base = bdd / name
        (base / "vega.dos").mkdir(parents=True)
        (base / "vega.exe").write_bytes(b"x")
        return base

    def test_run_from_bdd_picks_the_base_inside(self):
        with tempfile.TemporaryDirectory() as tmp:
            bdd = Path(tmp) / "VEGACS" / "BDD"
            base = self._base(bdd, "vega")  # pas "MAIN"
            (bdd / "vega_toolbox_5.0.7.exe").write_bytes(b"x")
            self.assertEqual(migration.guess_base_from_folder(bdd), str(base))
            self.assertEqual(migration.guess_base_from_folder(base), str(base))

    def test_several_bases_no_guess(self):
        with tempfile.TemporaryDirectory() as tmp:
            bdd = Path(tmp) / "VEGACS" / "BDD"
            self._base(bdd, "vega")
            self._base(bdd, "MAIN")
            self.assertIsNone(migration.guess_base_from_folder(bdd))


class AuditDirTests(unittest.TestCase):
    def test_audit_follows_base(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "MAIN"
            (base / "vega.dos").mkdir(parents=True)
            logger = audit.AuditLogger(_Logger(), tool_version="test")
            logger.set_vega_root(str(base))
            # V6 pas encore extrait : journal en attente dans vega.dos (V6 n'est pas cree).
            logger.log_action("avant_v6")
            vega_dos = base / "vega.dos"
            self.assertTrue((vega_dos / audit.JSON_NAME).is_file())
            self.assertFalse((vega_dos / "V6").exists())
            # Le paquet est extrait : l'ecrit suivant fusionne tout dans V6.
            v6 = vega_dos / "V6"
            v6.mkdir()
            logger.log_action("apres_v6")
            self.assertTrue((v6 / audit.JSON_NAME).is_file())
            self.assertTrue((v6 / audit.HTML_NAME).is_file())
            self.assertFalse((vega_dos / audit.JSON_NAME).exists())
            self.assertFalse((vega_dos / audit.HTML_NAME).exists())
            actions = [e["action"] for e in logger._load_entries(v6)]
            self.assertEqual(actions, ["avant_v6", "apres_v6"])

    def test_fallback_without_vega_dos(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(audit.audit_dir_for_root(tmp))
            self.assertIsNone(audit.audit_dir_for_root(""))
            logger = audit.AuditLogger(_Logger())
            logger.set_vega_root(tmp)
            self.assertEqual(logger.audit_dir, audit._default_audit_dir())


if __name__ == "__main__":
    unittest.main()
