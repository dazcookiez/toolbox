"""Auto-update via GitHub Releases.

Les binaires sont publies dans un depot GitHub PUBLIC dedie (UPDATE_REPO),
le code source restant dans un depot prive. Chaque release contient :
  - les exe (un par saveur de build, cf. EXE_ASSET_NAMES)
  - latest.json : { "version", "notes", "sha256": { nom_exe: empreinte } }

Pipeline :
  1. check() lit releases/latest/download/latest.json (simple redirection
     GitHub, pas de limite de l'API REST) -> version + empreinte attendue
  2. download_and_apply() telecharge l'exe de CETTE version, verifie son
     SHA-256, renomme l'exe courant en .old (permis par Windows meme en cours
     d'execution), pose le nouveau a sa place et le lance. Le caller (UI) doit
     quitter immediatement. Le .old est supprime au demarrage suivant.

Un exe dont l'empreinte ne correspond pas a latest.json n'est jamais applique.

Pre-requis : version compilee (sys.frozen). En mode source, l'update affiche
juste la nouvelle version sans rien faire.
"""
import hashlib
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path
from urllib.request import Request, urlopen

from ._common import DOWNLOAD_USER_AGENT, OperationError
from ._compat import build_flavor


UPDATE_REPO = "dazcookiez/toolbox_releases"
_RELEASES_BASE = f"https://github.com/{UPDATE_REPO}/releases"
LATEST_MANIFEST_URL = f"{_RELEASES_BASE}/latest/download/latest.json"

# Nom de l'asset a telecharger selon la saveur du build. CRITIQUE : un poste
# Windows 7 execute le build legacy (Python 3.8) ; s'il telechargeait l'exe
# moderne (Python 3.12, Windows 8.1+) il ne redemarrerait plus. Chaque saveur
# ne se met donc a jour qu'avec son propre binaire.
EXE_ASSET_NAMES = {
    "modern": "vega_toolbox.exe",
    "legacy_x64": "vega_toolbox_legacy_x64.exe",
    "legacy_x86": "vega_toolbox_legacy_x86.exe",
}


def expected_asset_name():
    return EXE_ASSET_NAMES.get(build_flavor(), "vega_toolbox.exe")


def parse_version(value):
    # "v3.7.7" ou "3.7.7" ou "3.7.7 (beta)" -> (3, 7, 7). None si format inattendu.
    value = (value or "").lstrip("v ").strip()
    m = re.match(r"^(\d+)\.(\d+)\.(\d+)", value)
    if not m:
        return None
    return tuple(int(g) for g in m.groups())


def _http_get_json(url, timeout=15):
    req = Request(url, headers={
        "User-Agent": DOWNLOAD_USER_AGENT,
        "Accept": "application/json",
    })
    with urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="ignore"))


def fetch_latest_release():
    # latest.json de la derniere release -> version, notes, empreinte de notre exe.
    data = _http_get_json(LATEST_MANIFEST_URL)
    version = str(data.get("version", "")).lstrip("v")
    # On exige une correspondance EXACTE avec l'asset de notre saveur : pas de
    # repli sur un autre binaire, qui rendrait le poste inutilisable.
    wanted = expected_asset_name()
    sha256 = (data.get("sha256") or {}).get(wanted)
    exe_url = f"{_RELEASES_BASE}/download/v{version}/{wanted}" if sha256 else None
    return {
        "version": version,
        "tag": f"v{version}",
        "exe_url": exe_url,
        "sha256": (sha256 or "").lower() or None,
        "name": f"Vega Toolbox {version}",
        "description": data.get("notes") or "",
    }


def _file_sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class UpdateChecker:
    def __init__(self, logger, current_version):
        self.logger = logger
        self.current_version = current_version
        # Cache du dernier check pour reutiliser l'URL exe sans re-fetch.
        self.last_check = None

    def is_frozen(self):
        return bool(getattr(sys, "frozen", False))

    def check(self):
        # Retourne dict { current, remote, has_update, exe_url, sha256, source } ou None.
        try:
            rel = fetch_latest_release()
        except Exception as exc:
            self.logger.warn(f"Verification mise a jour impossible : {exc}")
            return None
        remote_version = rel["version"]
        exe_url = rel["exe_url"]
        source = "release"
        release_notes = rel.get("description", "")

        cur = parse_version(self.current_version)
        rem = parse_version(remote_version)
        if not cur or not rem:
            return None
        result = {
            "current": self.current_version,
            "remote": remote_version,
            "has_update": rem > cur,
            "exe_url": exe_url,
            "sha256": rel["sha256"],
            "source": source,
            "release_notes": release_notes,
        }
        self.last_check = result
        return result

    def download_and_apply(self, on_progress=None):
        # Pipeline: download -> verif SHA-256 -> swap exe (.old) -> lance le nouveau.
        # Le caller (UI) doit quitter immediatement apres.
        notify = on_progress or (lambda _step, _msg: None)

        if not self.is_frozen():
            raise OperationError(
                "Auto-update reserve a la version compilee (vega_toolbox.exe). "
                "En mode source, mettez a jour via git pull."
            )

        # On a besoin d'une URL d'exe : utilise le cache si dispo, sinon re-check.
        if not self.last_check or not self.last_check.get("exe_url"):
            self.check()
        if not self.last_check or not self.last_check.get("exe_url"):
            raise OperationError(
                "Impossible de localiser l'executable de mise a jour "
                "(release GitHub introuvable ou sans binaire pour ce poste)."
            )
        exe_url = self.last_check["exe_url"]
        expected_sha256 = self.last_check.get("sha256")

        notify("download", "Telechargement de la nouvelle version...")
        target = Path(tempfile.gettempdir()) / "vega_toolbox_update.exe"
        req = Request(exe_url, headers={"User-Agent": DOWNLOAD_USER_AGENT})
        try:
            with urlopen(req, timeout=300) as resp, open(target, "wb") as out:
                shutil.copyfileobj(resp, out, length=1024 * 1024)
        except Exception as exc:
            raise OperationError(f"Telechargement update echoue : {exc}") from exc

        if not target.exists() or target.stat().st_size < 1_000_000:
            raise OperationError(
                f"Update telechargee invalide (taille = {target.stat().st_size if target.exists() else 0})."
            )

        notify("verify", "Verification de l'empreinte SHA-256...")
        actual_sha256 = _file_sha256(target)
        if not expected_sha256 or actual_sha256 != expected_sha256:
            try:
                target.unlink()
            except OSError:
                pass
            raise OperationError(
                "Update refusee : l'empreinte SHA-256 du fichier telecharge ne "
                "correspond pas a celle publiee dans la release."
            )

        current_exe = Path(sys.executable)
        notify("apply", "Remplacement de l'executable...")
        self._swap_executable(target, current_exe)
        notify("apply", "Relance de la nouvelle version...")
        self._launch(current_exe)

    @staticmethod
    def _swap_executable(new_exe, current_exe):
        # Windows autorise a RENOMMER un exe en cours d'execution (pas a le
        # supprimer ni a l'ecraser). On renomme donc l'exe courant en .old,
        # on pose le nouveau a sa place, et le .old est supprime au prochain
        # demarrage (cleanup_previous_update). Plus de batch externe : l'ancien
        # batch tournait dans une boucle "move / ping" infinie des que le move
        # echouait (chemin avec accents mal lu par cmd, fichier source absent,
        # exe verrouille...), ce qui ouvrait une fenetre ping apres l'autre.
        current_exe = Path(current_exe)
        old_exe = current_exe.with_name(current_exe.name + OLD_SUFFIX)
        try:
            if old_exe.exists():
                old_exe.unlink()
        except OSError as exc:
            raise OperationError(
                f"Impossible de supprimer l'ancienne sauvegarde {old_exe.name} : {exc}"
            ) from exc
        try:
            current_exe.rename(old_exe)
        except OSError as exc:
            raise OperationError(
                f"Impossible de renommer {current_exe.name} (dossier en lecture seule "
                f"ou droits insuffisants ?) : {exc}"
            ) from exc
        try:
            # shutil.move gere le cas %TEMP% et exe sur des volumes differents.
            shutil.move(str(new_exe), str(current_exe))
        except Exception as exc:
            # Rollback : on remet l'exe d'origine en place, le poste reste utilisable.
            try:
                if current_exe.exists():
                    current_exe.unlink()
                old_exe.rename(current_exe)
            except OSError:
                pass
            raise OperationError(f"Remplacement de l'executable echoue : {exc}") from exc

    @staticmethod
    def _launch(exe_path):
        # os.startfile passe par ShellExecute : gere l'elevation UAC (uac_admin)
        # la ou CreateProcess echouerait (ERROR_ELEVATION_REQUIRED).
        import os
        try:
            os.startfile(str(exe_path))
        except OSError as exc:
            raise OperationError(
                f"Mise a jour installee mais relance impossible : {exc}. "
                "Relancez Vega Toolbox manuellement."
            ) from exc


OLD_SUFFIX = ".old"


def cleanup_previous_update(logger=None):
    # Appele au demarrage : supprime l'exe .old laisse par la mise a jour
    # precedente (encore verrouille tant que l'ancien process n'a pas fini de
    # sortir : on reessaie quelques fois, sans jamais bloquer) et le batch des
    # versions <= 5.0.4 s'il traine encore dans %TEMP%.
    import time
    if not getattr(sys, "frozen", False):
        return
    old_exe = Path(sys.executable + OLD_SUFFIX)
    for _ in range(10):
        if not old_exe.exists():
            break
        try:
            old_exe.unlink()
            break
        except OSError:
            time.sleep(1)
    else:
        if logger is not None:
            logger.warn(f"Ancien executable non supprime : {old_exe}")
    for stale in ("vega_toolbox_apply_update.bat", "vega_toolbox_update.exe"):
        try:
            (Path(tempfile.gettempdir()) / stale).unlink()
        except OSError:
            pass
