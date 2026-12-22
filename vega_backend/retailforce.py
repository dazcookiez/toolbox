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
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from urllib.request import Request, urlopen

try:
    import winreg
except ImportError:  # hors Windows (tests unitaires)
    winreg = None

from ._common import CREATE_NO_WINDOW, OperationError, handle_remove_readonly, is_admin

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


# Le service RF publie sa definition Swagger en local : "info.version" y donne
# la version complete (ex. 1.12.0.8696), le registre MSI n'en donne que 3
# morceaux (1.12.8696).
RF_SWAGGER_URL = "http://localhost:7678/swagger/v1/swagger.json"

# Dossiers supprimes par "Desinstaller" (procedure : desinstaller depuis le
# panneau de configuration puis supprimer RetailForce dans Program Files et
# ProgramData). ProgramData contient les journaux du service.
RETAILFORCE_LEFTOVER_PATHS = [
    Path(r"C:\Program Files\RetailForce"),
    Path(r"C:\ProgramData\RetailForce"),
]


def split_unc(path):
    """"\\\\HOTE\\partage\\reste" -> ("HOTE", "partage", "reste") ; None si pas UNC."""
    text = str(path).replace("/", "\\")
    if not text.startswith("\\\\") or text.startswith("\\\\?\\"):
        return None
    parts = text[2:].split("\\")
    if len(parts) < 2 or not parts[0] or not parts[1]:
        return None
    return parts[0], parts[1], "\\".join(p for p in parts[2:] if p)


def local_share_target(path, local_names, shares):
    """Chemin local equivalent d'un chemin UNC pointant sur CE poste.

    local_names : noms qui designent ce poste (nom NetBIOS, FQDN, localhost...).
    shares : {nom_partage_minuscule: dossier_local} (partages de ce poste).
    Retourne un Path local, ou None si le chemin n'est pas UNC, vise un autre
    poste ou un partage inconnu.
    """
    unc = split_unc(path)
    if not unc:
        return None
    host, share, rest = unc
    if host.lower() not in {n.lower() for n in local_names if n}:
        return None
    base = shares.get(share.lower())
    if not base:
        return None
    return Path(base) / rest if rest else Path(base)


def _local_host_names():
    import socket

    names = {"localhost", "127.0.0.1", "::1", "."}
    for getter in (socket.gethostname, socket.getfqdn):
        try:
            name = getter()
        except Exception:
            continue
        names.add(name)
        names.add(name.split(".")[0])
    if os.environ.get("COMPUTERNAME"):
        names.add(os.environ["COMPUTERNAME"])
    return names


def _local_shares():
    # Partages SMB de ce poste : HKLM\SYSTEM\CurrentControlSet\Services\
    # LanmanServer\Shares, une valeur REG_MULTI_SZ par partage avec "Path=...".
    shares = {}
    if winreg is None:
        return shares
    try:
        key = winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"SYSTEM\CurrentControlSet\Services\LanmanServer\Shares",
        )
    except OSError:
        return shares
    try:
        index = 0
        while True:
            try:
                name, value, _kind = winreg.EnumValue(key, index)
            except OSError:
                break
            index += 1
            lines = value if isinstance(value, (list, tuple)) else [str(value)]
            for line in lines:
                if str(line).lower().startswith("path="):
                    shares[name.lower()] = str(line)[5:]
                    break
    finally:
        winreg.CloseKey(key)
    return shares


def _unc_of_mapped_drive(path):
    # Lecteur reseau (ex. Z:\...) -> chemin UNC via WNetGetConnectionW.
    text = str(path)
    if len(text) < 2 or text[1] != ":":
        return None
    try:
        import ctypes

        if ctypes.windll.kernel32.GetDriveTypeW(text[:2] + "\\") != 4:  # DRIVE_REMOTE
            return None
        buf = ctypes.create_unicode_buffer(1024)
        size = ctypes.c_ulong(len(buf))
        if ctypes.windll.mpr.WNetGetConnectionW(text[:2], buf, ctypes.byref(size)) != 0:
            return None
        return buf.value.rstrip("\\") + text[2:]
    except Exception:
        return None


def resolve_local_folder(folder):
    """Dossier local a utiliser pour lancer l'installeur / la MAJ RetailForce.

    Le programme de mise a jour RF (script PowerShell compile) construit le
    chemin du MSI a partir du dossier courant : lance depuis un partage
    (\\\\serveur\\...), msiexec recoit "...\\Microsoft.PowerShell.Core\\FileSystem::\\\\..."
    (desinstallation OK, reinstallation ratee). En production la toolbox
    tourne sur le serveur : un partage de ce poste est converti en son dossier
    local (\\\\SERVEUR\\vegacs\\BDD\\MAIN -> C:\\VEGACS\\BDD\\MAIN).

    Retourne (dossier_local, deja_local). deja_local=False signifie que le
    dossier est sur un autre poste : l'appelant en fait une copie locale.
    """
    folder = Path(folder)
    unc = str(folder) if split_unc(folder) else _unc_of_mapped_drive(folder)
    if not unc:
        return folder, True
    local = local_share_target(unc, _local_host_names(), _local_shares())
    if local is not None and local.is_dir():
        return local, True
    return folder, False


def config_backup_root(vega_root):
    # Les sauvegardes de Config vont dans <base>\vega.dos.
    return Path(vega_root) / "vega.dos"


def find_config_dirs():
    # Dossier(s) Config de RetailForce (ex. C:\Program Files\RetailForce\
    # Fiscal Webservice\Config). On cherche un niveau sous chaque dossier
    # RetailForce pour suivre un eventuel renommage du sous-dossier.
    found = []
    for root in RETAILFORCE_LEFTOVER_PATHS:
        if not root.is_dir():
            continue
        for candidate in [root / "Config", *root.glob("*/Config")]:
            if candidate.is_dir():
                found.append(candidate)
    return found


def backup_config(vega_root, now=None):
    """Copie le(s) dossier(s) Config RF dans <base>\\vega.dos\\RetailForce_Config_<date>.

    Chaque desinstallation cree un nouveau dossier date (une ancienne copie
    n'est jamais ecrasee). Retourne le dossier de sauvegarde, ou None s'il n'y
    avait rien a sauvegarder. Leve OperationError si la copie echoue.
    """
    import datetime

    configs = find_config_dirs()
    if not configs:
        return None
    if not vega_root or not Path(vega_root).is_dir():
        raise OperationError(
            "Choisissez la base Vega : la configuration RetailForce y est sauvegardée "
            "(vega.dos) avant la désinstallation."
        )
    vega_dos = config_backup_root(vega_root)
    if not vega_dos.is_dir():
        raise OperationError(f"Dossier {vega_dos} introuvable : sauvegarde de la configuration impossible.")
    stamp = (now or datetime.datetime.now()).strftime("%Y%m%d_%H%M%S")
    target = vega_dos / f"RetailForce_Config_{stamp}"
    suffix = 1
    while target.exists():
        suffix += 1
        target = vega_dos / f"RetailForce_Config_{stamp}_{suffix}"
    try:
        for config in configs:
            # Garde le chemin d'origine sous la sauvegarde :
            # RetailForce_Config_<date>\Program Files\RetailForce\Fiscal Webservice\Config
            relative = Path(*config.parts[1:]) if config.anchor else config
            shutil.copytree(config, target / relative)
    except Exception as exc:
        raise OperationError(
            f"Sauvegarde de la configuration RetailForce impossible ({exc}). "
            "Désinstallation annulée, rien n'a été supprimé."
        ) from exc
    return target


def local_copy(folder):
    """Copie le dossier dans %TEMP%\\VegaToolbox (paquet sur un AUTRE poste)."""
    folder = Path(folder)
    target = Path(tempfile.gettempdir()) / "VegaToolbox" / folder.name
    if target.exists():
        shutil.rmtree(target, onerror=handle_remove_readonly)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(folder, target)
    return target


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
        # Version installee pour l'accueil, ou None si absent. Source 1 : la
        # page Swagger du service (version complete, ex. 1.12.0.8696). Si le
        # service ne repond pas (arrete, en cours de demarrage), on lit le
        # registre : il ne faut pas afficher "Non installe" a tort.
        version = self.swagger_version()
        if version:
            return version
        info = self.detect_installed()
        return info["version"] if info else None

    def swagger_version(self, timeout=3):
        try:
            req = Request(RF_SWAGGER_URL, headers={"Accept": "application/json"})
            with urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="ignore"))
            version = str((data.get("info") or {}).get("version") or "").strip()
            return version or None
        except Exception:
            return None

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
        local = self._local_copy(package)
        msi = local / msi.name
        self.logger.info(f"Lancement de l'installeur RetailForce : {msi}")
        try:
            subprocess.Popen(["msiexec", "/i", str(msi)], cwd=str(local))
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
        local = self._local_copy(package)
        updater = local / updater.name
        self.logger.info(f"Lancement de la mise à jour RetailForce (admin) : {updater}")
        _run_as_admin(updater, cwd=local)
        return package

    def _local_copy(self, package):
        # Dossier local du paquet : le dossier lui-meme, ou son chemin local
        # si la base a ete ouverte via le partage de ce poste. Copie dans
        # %TEMP% seulement si le paquet est sur un autre poste.
        local, is_local = resolve_local_folder(package["folder"])
        if is_local:
            if local != package["folder"]:
                self.logger.info(f"Paquet RetailForce lancé depuis son dossier local : {local}")
            return local
        try:
            local = local_copy(package["folder"])
        except Exception as exc:
            raise OperationError(f"Copie locale du paquet RetailForce impossible : {exc}") from exc
        self.logger.info(f"Paquet RetailForce sur un autre poste, copié en local : {local}")
        return local

    # ------------------------- Desinstallation -------------------

    def uninstall(self, vega_root, on_progress=None):
        # Procedure : sauvegarde du dossier Config RF dans <base>\vega.dos,
        # desinstallation (equivalent panneau de configuration, msiexec /x en
        # silencieux) puis suppression des dossiers RetailForce de Program
        # Files et ProgramData. Requiert l'administrateur. Si la sauvegarde
        # echoue, rien n'est desinstalle ni supprime.
        if not is_admin():
            raise OperationError(
                "La désinstallation RetailForce requiert de lancer la toolbox en administrateur."
            )
        notify = on_progress or (lambda _msg: None)
        notify("Sauvegarde de la configuration RetailForce...")
        backup = backup_config(vega_root)
        if backup:
            self.logger.info(f"Configuration RetailForce sauvegardée : {backup}")
        existing = self.detect_installed()
        if existing:
            notify(f"Désinstallation de {existing['display_name']} {existing['version']}...")
            self._msi_uninstall(existing)
        else:
            notify("RetailForce n'apparaît pas dans les programmes installés.")
        notify("Suppression des dossiers RetailForce...")
        removed, failed = [], []
        for path in RETAILFORCE_LEFTOVER_PATHS:
            if not path.exists():
                continue
            try:
                shutil.rmtree(path, onerror=handle_remove_readonly)
                removed.append(str(path))
                self.logger.info(f"Dossier supprimé : {path}")
            except Exception as exc:
                failed.append(f"{path} ({exc})")
                self.logger.warn(f"Suppression incomplète {path} : {exc}")
        return {
            "previous_version": existing["version"] if existing else None,
            "config_backup": str(backup) if backup else None,
            "removed": removed,
            "failed": failed,
        }

    def _msi_uninstall(self, info):
        key_name = info.get("key_name", "")
        if not (key_name.startswith("{") and key_name.endswith("}")):
            raise OperationError(
                f"Code produit RetailForce introuvable ({key_name}). Désinstallez depuis le panneau de configuration."
            )
        cmd = ["msiexec", "/x", key_name, "/qn", "/norestart"]
        self.logger.info(f"Commande désinstallation : {' '.join(cmd)}")
        try:
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=600,
                                    creationflags=CREATE_NO_WINDOW)
        except subprocess.TimeoutExpired as exc:
            raise OperationError("Désinstallation RetailForce : délai dépassé (10 minutes).") from exc
        # 0 = OK, 3010 = OK redemarrage requis, 1605 = produit deja absent.
        if result.returncode not in (0, 3010, 1605):
            raise OperationError(
                f"msiexec /x a renvoyé le code {result.returncode}. "
                f"{(result.stderr or result.stdout or '').strip()}"
            )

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
    "RETAILFORCE_LEFTOVER_PATHS",
    "backup_config",
    "config_backup_root",
    "RF_PACKAGE_PREFIX",
    "RetailForceManager",
    "find_rf_package",
    "rf_package_version",
]

