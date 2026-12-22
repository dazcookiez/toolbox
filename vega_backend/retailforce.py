"""RetailForce Fiscal Webservice : installation et mise a jour depuis le paquet telecharge.

Depuis 5.0.7, la toolbox n'embarque plus de version cible de RetailForce et ne
telecharge plus le MSI sur retailforce.cloud. Le paquet RF est publie sur
https://telechargement.quatuhore.fr/VEGA6/RF/ (ex. MAJ_RF_1.12.zip) ; l'onglet
Telechargement le recupere et l'extrait dans <base>\\vega.dos\\V6, ce qui donne :

    <base>\\vega.dos\\V6\\MAJ_RF_1.12\\SetupFiscalWebservice.x64.1.12.0.8696.msi
    <base>\\vega.dos\\V6\\MAJ_RF_1.12\\UpdateAuto-RetailForceClient.exe

Les boutons de l'accueil se contentent ensuite de :
  - Installer : lancer le MSI du paquet RF le plus recent ;
  - Mettre a jour : lancer l'exe de mise a jour du paquet, en administrateur.

La version installee est lue dans le registre (cles Uninstall x64 + WOW6432Node).
"""
import re
import subprocess
from pathlib import Path

try:
    import winreg
except ImportError:  # hors Windows (tests unitaires)
    winreg = None

from ._common import OperationError

# Equivaut a _common.V6_TARGET_REL, ecrit en deux morceaux pour rester portable.
V6_TARGET_REL = Path("vega.dos") / "V6"


# Prefixe des paquets RF publies sur le serveur (MAJ_RF_<version>.zip) et du
# dossier obtenu apres extraction.
RF_PACKAGE_PREFIX = "MAJ_RF_"
_RF_VERSION_RE = re.compile(r"^MAJ_RF_(\d+(?:\.\d+)*)", re.IGNORECASE)


def rf_package_version(name):
    """Version d'un paquet RF a partir de son nom ("MAJ_RF_1.12.zip" -> (1, 12)).

    Retourne None si le nom n'est pas celui d'un paquet RF.
    """
    match = _RF_VERSION_RE.match(Path(str(name)).name)
    if not match:
        return None
    return tuple(int(part) for part in match.group(1).split("."))


def _version_label(version_tuple):
    return ".".join(str(part) for part in version_tuple)


def find_rf_package(vega_root):
    """Cherche le paquet RF le plus recent extrait dans <base>\\vega.dos\\V6.

    Retourne un dict {folder, version, msi, updater} ou None si aucun paquet
    n'a encore ete telecharge. msi / updater valent None s'ils manquent.
    """
    if not vega_root:
        return None
    v6 = Path(vega_root).expanduser() / V6_TARGET_REL
    if not v6.is_dir():
        return None
    candidates = []
    try:
        for child in v6.iterdir():
            if not child.is_dir():
                continue
            version = rf_package_version(child.name)
            if version is not None:
                candidates.append((version, child))
    except OSError:
        return None
    if not candidates:
        return None
    version, folder = max(candidates, key=lambda c: c[0])
    msis = sorted(folder.glob("*.msi"))
    # On prefere le MSI 64 bits s'il y en a plusieurs (le paquet actuel n'en
    # fournit qu'un, en x64).
    msi = next((m for m in msis if "x64" in m.name.lower()), msis[0] if msis else None)
    exes = sorted(folder.glob("*.exe"))
    updater = next((e for e in exes if "update" in e.name.lower()), exes[0] if exes else None)
    return {
        "folder": folder,
        "version": _version_label(version),
        "msi": msi,
        "updater": updater,
    }


class RetailForceManager:
    def __init__(self, logger):
        self.logger = logger

    # ------------------------- Detection -------------------------

    def detect_installed(self):
        # Scan les 2 emplacements registre uninstall (x64 + WOW6432Node) et retourne
        # le 1er match RetailForce / Fiscal Webservice.
        if winreg is None:
            return None
        for base in (
            r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall",
            r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall",
        ):
            match = self._scan_uninstall_key(winreg.HKEY_LOCAL_MACHINE, base)
            if match:
                return match
        return None

    def installed_version(self):
        # Version installee pour l'accueil : "1.11.23.8686", ou None si absent.
        info = self.detect_installed()
        return info["version"] if info else None

    def _scan_uninstall_key(self, hive, base_path):
        try:
            base = winreg.OpenKey(hive, base_path)
        except OSError:
            return None
        try:
            index = 0
            while True:
                try:
                    sub_name = winreg.EnumKey(base, index)
                except OSError:
                    break
                index += 1
                try:
                    sub = winreg.OpenKey(base, sub_name)
                except OSError:
                    continue
                try:
                    info = self._read_values(sub)
                finally:
                    winreg.CloseKey(sub)
                display = (info.get("DisplayName") or "").lower()
                if "retailforce" in display or "fiscal webservice" in display:
                    return {
                        "key_name": sub_name,
                        "display_name": info.get("DisplayName") or "RetailForce",
                        "version": info.get("DisplayVersion") or "?",
                        "install_location": info.get("InstallLocation") or "",
                    }
        finally:
            winreg.CloseKey(base)
        return None

    @staticmethod
    def _read_values(key):
        result = {}
        index = 0
        while True:
            try:
                name, value, _kind = winreg.EnumValue(key, index)
            except OSError:
                break
            index += 1
            if isinstance(value, str):
                result[name] = value
        return result

    # ------------------------- Actions ---------------------------

    def find_package(self, vega_root):
        return find_rf_package(vega_root)

    def launch_installer(self, vega_root):
        # Lance le MSI du paquet RF telecharge (assistant d'installation normal,
        # Windows demande l'elevation si besoin). Ne bloque pas la toolbox.
        package = self._require_package(vega_root)
        msi = package["msi"]
        if not msi or not msi.is_file():
            raise OperationError(f"Aucun installeur .msi trouvé dans {package['folder']}.")
        self.logger.info(f"Lancement de l'installeur RetailForce : {msi}")
        try:
            subprocess.Popen(["msiexec", "/i", str(msi)], cwd=str(package["folder"]))
        except Exception as exc:
            raise OperationError(f"Impossible de lancer {msi.name} : {exc}") from exc
        return package

    def launch_updater(self, vega_root):
        # Lance l'exe de mise a jour du paquet RF en administrateur (verbe
        # "runas" : l'UAC s'affiche si la toolbox n'est pas deja elevee).
        package = self._require_package(vega_root)
        updater = package["updater"]
        if not updater or not updater.is_file():
            raise OperationError(f"Aucun programme de mise à jour (.exe) trouvé dans {package['folder']}.")
        self.logger.info(f"Lancement de la mise à jour RetailForce (admin) : {updater}")
        _run_as_admin(updater, cwd=package["folder"])
        return package

    def _require_package(self, vega_root):
        package = find_rf_package(vega_root)
        if not package:
            target = Path(vega_root) / V6_TARGET_REL if vega_root else "vega.dos\\V6"
            raise OperationError(
                f"Aucun paquet RetailForce (MAJ_RF_*) trouvé dans {target}. "
                "Téléchargez-le depuis l'onglet Téléchargement."
            )
        return package


def _run_as_admin(path, cwd=None):
    import ctypes

    # ShellExecuteW renvoie une valeur > 32 en cas de succes. 5 = acces refuse,
    # 1223 (via GetLastError) = UAC refusee par l'utilisateur.
    result = ctypes.windll.shell32.ShellExecuteW(
        None, "runas", str(path), None, str(cwd) if cwd else None, 1,
    )
    if result <= 32:
        if result == 5:
            raise OperationError("Lancement en administrateur refusé (UAC annulée ?).")
        raise OperationError(f"Impossible de lancer {Path(path).name} (code {result}).")
    return result


__all__ = [
    "RF_PACKAGE_PREFIX",
    "RetailForceManager",
    "find_rf_package",
    "rf_package_version",
]

