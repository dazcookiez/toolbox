import tkinter as tk
from pathlib import Path
from tkinter import filedialog

from vega_backend import OperationError, is_admin
from vega_backend.migration import resolve_vega_folder
from vega_security import load_pinned_vega_root, save_pinned_vega_root

from ..theme import (
    ACCENT_BLUE,
    APP_TITLE,
    APP_VERSION_LABEL,
    ERROR_COLOR,
    MUTED_TEXT,
    OK_COLOR,
    PANEL_BG,
    WHITE_BG,
    WINDOW_BG,
)
from ..widgets import tool_button
from ._home_checks import HomeChecksMixin


STATUS_UNKNOWN = "Non vérifié"


class HomeView(HomeChecksMixin, tk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, bg=WINDOW_BG, padx=14, pady=12)
        self.app = app

        self.firewall_var = tk.StringVar(value=STATUS_UNKNOWN)
        self.impressions_var = tk.StringVar(value=STATUS_UNKNOWN)
        self.structure_var = tk.StringVar(value=STATUS_UNKNOWN)
        self.hfsql_var = tk.StringVar(value=STATUS_UNKNOWN)
        self.json_var = tk.StringVar(value=STATUS_UNKNOWN)
        self.openfiles_var = tk.StringVar(value=STATUS_UNKNOWN)
        self.vega_root_var = tk.StringVar(value=str(Path.cwd()))
        self.root_status_var = tk.StringVar(value="Cliquez sur « Tout vérifier » pour détecter.")

        self.firewall_label = None
        self.impressions_label = None
        self.structure_label = None
        self.hfsql_label = None
        self.json_label = None
        self.openfiles_label = None
        self.root_value_label = None
        self.root_status_label = None

        # Bouton "Bases" de l'accueil : liste les bases trouvees par "Tout
        # verifier" + choix manuel d'un dossier + retour a la detection auto.
        # La base choisie est memorisee (vega_security.save_pinned_vega_root)
        # et pilote tout l'outil (Migration, Nettoyage, Telechargement,
        # Nomserve, HFSQL, audit).
        self.home_bases_button = None
        self._detected_roots = []

        # Outils tiers (Notepad++ + JsonTools).
        self.notepad_status_var = tk.StringVar(value="")
        self.notepad_status_label = None
        self.notepad_button = None

        # Reinstallation RetailForce.
        self.retailforce_status_var = tk.StringVar(value="")
        self.retailforce_status_label = None
        self.retailforce_button = None
        self.retailforce_update_button = None
        self.retailforce_uninstall_button = None
        self.retailforce_version_var = tk.StringVar(value=STATUS_UNKNOWN)
        self.retailforce_version_label = None

        self.columnconfigure(0, weight=1)
        self.build_banner()
        self.build_root_panel()
        self.build_status_panel()
        self.build_shortcuts_panel()
        self.build_tools_panel()

    def build_banner(self):
        banner = tk.Frame(self, bg=PANEL_BG, bd=1, relief="groove", padx=14, pady=10)
        banner.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        banner.columnconfigure(0, weight=1)
        # Reference exposee pour le mode Tutoriel.
        self.banner_frame = banner

        tk.Label(
            banner,
            text=f"Bienvenue dans {APP_TITLE}",
            bg=PANEL_BG,
            font=("Tahoma", 14, "bold"),
            anchor="w",
        ).grid(row=0, column=0, sticky="w")

        tk.Label(
            banner,
            text="Outil interne de migration et support VEGA6. Tableau de bord en lecture seule — utilisez les modules à gauche pour les actions.",
            bg=PANEL_BG,
            fg=MUTED_TEXT,
            font=("Tahoma", 9),
            anchor="w",
            wraplength=760,
            justify="left",
        ).grid(row=1, column=0, sticky="w", pady=(4, 0))

        tk.Label(
            banner,
            text=f"Version {APP_VERSION_LABEL}",
            bg=PANEL_BG,
            fg=MUTED_TEXT,
            font=("Tahoma", 8),
            anchor="e",
        ).grid(row=0, column=1, rowspan=2, sticky="e", padx=(10, 0))

    def build_root_panel(self):
        # Racine Vega : auto-detectee ou choisie a la main (bouton "Choisir...").
        panel = tk.LabelFrame(self, text="Racine Vega", padx=12, pady=10, bg=WINDOW_BG)
        panel.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        panel.columnconfigure(0, weight=1)
        self.root_panel_frame = panel

        self.root_value_label = tk.Label(
            panel,
            textvariable=self.vega_root_var,
            bg=WINDOW_BG,
            fg=ACCENT_BLUE,
            font=("Tahoma", 9, "bold"),
            anchor="w",
            justify="left",
            wraplength=760,
        )
        self.root_value_label.grid(row=0, column=0, sticky="w")

        self.root_status_label = tk.Label(
            panel,
            textvariable=self.root_status_var,
            bg=WINDOW_BG,
            fg=MUTED_TEXT,
            font=("Tahoma", 8),
            anchor="w",
            justify="left",
            wraplength=760,
        )
        self.root_status_label.grid(row=1, column=0, sticky="w", pady=(2, 0))

        # Choix manuel : dossier VegaCS (on liste ses bases) ou dossier d'une
        # base (ex. C:\VEGACS\BDD\MAIN). Utile pour les hotels multi-bases ou
        # un Vega installe ailleurs que sur C:.
        tool_button(
            panel,
            text="Choisir...",
            command=self.choose_root_manually,
            image=self.app.icons.get("parcourir"),
            anchor="center",
        ).grid(row=0, column=1, rowspan=2, sticky="e", padx=(10, 0))

    def build_status_panel(self):
        # Section etat du poste : 6 lignes en lecture seule + bouton "Tout verifier" en bas.
        # Aucun check automatique : l'utilisateur declenche la verification manuellement.
        panel = tk.LabelFrame(self, text="État du poste", padx=12, pady=10, bg=WINDOW_BG)
        panel.grid(row=2, column=0, sticky="ew", pady=(0, 10))
        self.status_panel_frame = panel
        panel.columnconfigure(0, weight=0, minsize=170)
        panel.columnconfigure(1, weight=1, minsize=120)

        self._status_row(
            panel, 0, "Administrateur",
            "OUI" if is_admin() else "NON",
            OK_COLOR if is_admin() else ERROR_COLOR,
        )
        self.firewall_label = self._status_row(panel, 1, "Pare-feu TCP 7678", STATUS_UNKNOWN, MUTED_TEXT)
        self.impressions_label = self._status_row(panel, 2, "C:\\ImpressionsVega", STATUS_UNKNOWN, MUTED_TEXT)
        self.structure_label = self._status_row(panel, 3, "Structure vega.dos\\V6", STATUS_UNKNOWN, MUTED_TEXT)
        self.hfsql_label = self._status_row(panel, 4, "Service HFSQL", STATUS_UNKNOWN, MUTED_TEXT)
        self.json_label = self._status_row(panel, 5, "JSON RetailForce", STATUS_UNKNOWN, MUTED_TEXT)
        self.openfiles_label = self._status_row(panel, 6, "Fichiers ouverts base", STATUS_UNKNOWN, MUTED_TEXT)

        actions = tk.Frame(panel, bg=WINDOW_BG)
        actions.grid(row=7, column=0, columnspan=2, sticky="ew", pady=(12, 0))
        tool_button(
            actions,
            text="Tout vérifier",
            command=self.run_full_check,
            image=self.app.icons.get("verifier"),
            anchor="center",
        ).pack(side="right")
        # Bouton "Bases" : grise au depart (aucun scan encore fait). Il se
        # degrise apres "Tout verifier" et permet de basculer la base ciblee
        # pour toutes les verifications.
        self.home_bases_button = tool_button(
            actions,
            text="Bases ▾",
            command=self.show_bases_menu,
            image=self.app.icons.get("database"),
            anchor="center",
        )
        self.home_bases_button.pack(side="right", padx=(0, 6))

    def build_shortcuts_panel(self):
        panel = tk.LabelFrame(self, text="Démarrage rapide", padx=12, pady=10, bg=WINDOW_BG)
        panel.grid(row=3, column=0, sticky="ew")
        self.shortcuts_panel_frame = panel
        for col in range(4):
            panel.columnconfigure(col, weight=1, uniform="shortcut")

        shortcuts = [
            ("Migration Vega", "lancer", self.app.show_migration_tab),
            ("Téléchargement", "parcourir", self.app.show_download_tab),
            ("Nettoyage Vega", "reparer", self.app.show_clean_tab),
            ("IP fixe", "actualiser", self.app.show_ip_tab),
        ]
        for col, (text, icon_key, cmd) in enumerate(shortcuts):
            tool_button(
                panel,
                text=text,
                command=cmd,
                image=self.app.icons.get(icon_key),
                anchor="center",
                padx=10,
                pady=10,
            ).grid(row=0, column=col, sticky="ew", padx=4)

    def build_tools_panel(self):
        # Outils complementaires : 2 colonnes cote a cote, taille uniforme.
        # tk.Button ne s'etire pas tout seul a sa cellule grid : on wrap dans un Frame +
        # button.pack(fill='x', expand=True) pour forcer le bouton a prendre la largeur du Frame.
        panel = tk.LabelFrame(self, text="Outils complémentaires", padx=12, pady=8, bg=WINDOW_BG)
        panel.grid(row=4, column=0, sticky="ew", pady=(10, 0))
        self.tools_panel_frame = panel
        panel.columnconfigure(0, weight=1, uniform="tools")
        panel.columnconfigure(1, weight=1, uniform="tools")

        npp_cell = tk.Frame(panel, bg=WINDOW_BG)
        npp_cell.grid(row=0, column=0, sticky="ew", padx=(0, 4))
        self.notepad_button = tool_button(
            npp_cell,
            text="Installer Notepad++ + JsonTools",
            command=self.install_notepad,
            image=self.app.icons.get("notepad"),
            anchor="w",
            padx=10,
            pady=6,
        )
        self.notepad_button.pack(fill="x", expand=True)

        self.notepad_status_label = tk.Label(
            panel,
            textvariable=self.notepad_status_var,
            bg=WINDOW_BG,
            fg=MUTED_TEXT,
            font=("Tahoma", 8),
            anchor="w",
            justify="left",
            wraplength=360,
        )
        self.notepad_status_label.grid(row=1, column=0, sticky="ew", padx=(0, 4), pady=(2, 0))

        # RetailForce : les boutons travaillent sur le paquet RF telecharge
        # (onglet Telechargement) et extrait dans <base>\vega.dos\V6. La
        # version installee s'affiche a droite apres "Tout verifier".
        rf_cell = tk.Frame(panel, bg=WINDOW_BG)
        rf_cell.grid(row=0, column=1, sticky="ew", padx=(4, 0))
        rf_cell.columnconfigure(0, weight=1)
        self.retailforce_button = tool_button(
            rf_cell,
            text="Installer RetailForce",
            command=self.install_retailforce,
            image=self.app.icons.get("money_euro"),
            anchor="w",
            padx=10,
            pady=6,
        )
        self.retailforce_button.grid(row=0, column=0, sticky="ew")

        self.retailforce_update_button = tool_button(
            rf_cell,
            text="Mettre à jour RetailForce",
            command=self.update_retailforce,
            image=self.app.icons.get("actualiser"),
            anchor="w",
            padx=10,
            pady=6,
        )
        self.retailforce_update_button.grid(row=1, column=0, sticky="ew", pady=(4, 0))

        self.retailforce_uninstall_button = tool_button(
            rf_cell,
            text="Désinstaller RetailForce",
            command=self.uninstall_retailforce,
            image=self.app.icons.get("bin"),
            anchor="w",
            padx=10,
            pady=6,
        )
        self.retailforce_uninstall_button.grid(row=2, column=0, sticky="ew", pady=(4, 0))

        # Version installee : texte neutre, pas de couleur ni de comparaison.
        version_box = tk.Frame(rf_cell, bg=WINDOW_BG)
        version_box.grid(row=0, column=1, rowspan=3, sticky="ns", padx=(8, 0))
        tk.Label(
            version_box,
            text="Version installée",
            bg=WINDOW_BG,
            fg=MUTED_TEXT,
            font=("Tahoma", 8),
        ).pack(anchor="w", expand=True, side="top")
        self.retailforce_version_label = tk.Label(
            version_box,
            textvariable=self.retailforce_version_var,
            bg=WINDOW_BG,
            font=("Tahoma", 9, "bold"),
            anchor="w",
        )
        self.retailforce_version_label.pack(anchor="w", expand=True, side="top")

        self.retailforce_status_label = tk.Label(
            panel,
            textvariable=self.retailforce_status_var,
            bg=WINDOW_BG,
            fg=MUTED_TEXT,
            font=("Tahoma", 8),
            anchor="w",
            justify="left",
            wraplength=360,
        )
        self.retailforce_status_label.grid(row=1, column=1, sticky="ew", padx=(4, 0), pady=(2, 0))

    def install_notepad(self):
        # Lance le pipeline complet en arriere-plan. Met a jour notepad_status_var en live
        # pour montrer la progression sans bloquer l'UI.
        if not self.app.confirm_action(
            APP_TITLE,
            "Installer / mettre à jour Notepad++ et le plugin JSON Tools ?\n\n"
            "L'installation se fait en silencieux et nécessite les droits administrateur.",
        ):
            return

        # Disable button during install.
        if self.notepad_button:
            self.notepad_button.configure(state="disabled")
        self._set_notepad_status("Préparation...", ACCENT_BLUE)

        def on_progress(step, message):
            # Appele depuis le worker thread : marshalling vers Tk.
            color = ACCENT_BLUE
            if step.endswith("install") and "installe" in message.lower():
                color = OK_COLOR
            self.after(0, lambda m=message, c=color: self._set_notepad_status(m, c))

        def on_success(result):
            if self.notepad_button:
                self.notepad_button.configure(state="normal")
            text = (
                f"✓ Notepad++ {result.get('npp_version', '?')} + "
                f"JsonTools {result.get('jsontools_version', '?')} installés"
            )
            self._set_notepad_status(text, OK_COLOR)
            self.app.set_status("Notepad++ et JsonTools installés.", OK_COLOR)
            self.app.audit.log_action(
                "notepad_jsontools_install",
                status="success",
                details={
                    "npp_version": result.get("npp_version"),
                    "jsontools_version": result.get("jsontools_version"),
                },
            )

        def on_error(error):
            if self.notepad_button:
                self.notepad_button.configure(state="normal")
            self._set_notepad_status(f"Échec : {error}", ERROR_COLOR)
            self.app.audit.log_action(
                "notepad_jsontools_install",
                status="failure",
                error=error,
            )

        self.app.run_task(
            "Installation Notepad++",
            lambda: self.app.notepad.install_npp_and_jsontools(on_progress=on_progress),
            on_success=on_success,
            on_error=on_error,
            key="notepad_install",
        )

    def _set_notepad_status(self, text, color):
        self.notepad_status_var.set(text)
        if self.notepad_status_label:
            self.notepad_status_label.configure(fg=color)

    # ---------- RetailForce (paquet telecharge dans vega.dos\V6) ----------

    def _rf_base(self):
        return self.vega_root_var.get().strip()

    def _rf_package_or_offer_download(self, then):
        # Retourne le paquet RF extrait dans la base, ou None. S'il manque,
        # propose de telecharger le dernier RF maintenant puis rappelle then().
        base = self._rf_base()
        if not base or not Path(base).is_dir():
            self._set_retailforce_status(
                "Choisissez d'abord la base Vega (Racine Vega ci-dessus).", ERROR_COLOR,
            )
            return None
        package = self.app.retailforce.find_package(base)
        if package:
            return package
        if self.app.confirm_action(
            APP_TITLE,
            "Aucun paquet RetailForce n'a encore été téléchargé dans cette base "
            f"({Path(base) / 'vega.dos' / 'V6'}).\n\n"
            "Télécharger la dernière version RetailForce maintenant ?",
        ):
            download_tab = self.app.modules.get("download")
            if download_tab is None:
                return None
            download_tab.set_vega_root(base)
            self._set_retailforce_status("Téléchargement du dernier RetailForce...", ACCENT_BLUE)
            # On affiche l'onglet Telechargement pour suivre la progression.
            self.app.show_download_tab()
            download_tab.download_latest(
                include_v6=False, include_rf=True, on_done=lambda _payload: then(),
            )
        return None

    def install_retailforce(self):
        # Lance simplement le MSI du paquet RF le plus recent.
        package = self._rf_package_or_offer_download(self.install_retailforce)
        if not package:
            return
        msi = package.get("msi")
        name = msi.name if msi else "(aucun .msi)"
        if not self.app.confirm_action(
            APP_TITLE,
            f"Lancer l'installation de RetailForce {package['version']} ?\n\n{name}",
        ):
            return
        # 2e securite : code de 4 fleches aleatoires (evite un clic accidentel).
        if not self._arrow_combo_challenge():
            self._set_retailforce_status("Installation annulée.", MUTED_TEXT)
            return
        try:
            self.app.retailforce.launch_installer(self._rf_base())
        except OperationError as exc:
            self._set_retailforce_status(f"Échec : {exc}", ERROR_COLOR)
            self.app.audit.log_action("retailforce_install", status="failure", error=str(exc))
            return
        self._set_retailforce_status(
            f"Installeur lancé : {name}. Relancez « Tout vérifier » une fois terminé.", MUTED_TEXT,
        )
        self.app.set_status(f"Installeur RetailForce {package['version']} lancé.", OK_COLOR)
        self.app.audit.log_action(
            "retailforce_install",
            status="success",
            details={"package": str(package["folder"]), "msi": name},
        )

    def update_retailforce(self):
        # Lance l'exe de mise a jour du paquet RF, en administrateur.
        package = self._rf_package_or_offer_download(self.update_retailforce)
        if not package:
            return
        updater = package.get("updater")
        name = updater.name if updater else "(aucun .exe)"
        try:
            self.app.retailforce.launch_updater(self._rf_base())
        except OperationError as exc:
            self._set_retailforce_status(f"Échec : {exc}", ERROR_COLOR)
            self.app.audit.log_action("retailforce_update", status="failure", error=str(exc))
            return
        self._set_retailforce_status(
            f"Mise à jour lancée en administrateur : {name}.", MUTED_TEXT,
        )
        self.app.set_status(f"Mise à jour RetailForce {package['version']} lancée.", OK_COLOR)
        self.app.audit.log_action(
            "retailforce_update",
            status="success",
            details={"package": str(package["folder"]), "exe": name},
        )

    def uninstall_retailforce(self):
        # Procedure : desinstaller depuis le panneau de configuration, puis
        # supprimer RetailForce dans Program Files et ProgramData.
        from vega_backend.retailforce import RETAILFORCE_LEFTOVER_PATHS, config_backup_root

        base = self._rf_base()
        if not base or not Path(base).is_dir():
            self._set_retailforce_status(
                "Choisissez d'abord la base Vega : la configuration RetailForce y est sauvegardée.",
                ERROR_COLOR,
            )
            return
        backup_dir = config_backup_root(base) / "RetailForce_Config_<date>"
        try:
            current = self.app.retailforce.detect_installed()
        except Exception:
            current = None
        what = (
            f"{current['display_name']} {current['version']}" if current
            else "RetailForce (non trouvé dans les programmes installés)"
        )
        folders = "\n".join(f"  • {p}" for p in RETAILFORCE_LEFTOVER_PATHS)
        if not self.app.confirm_action(
            APP_TITLE,
            f"Désinstaller {what} ?\n\n"
            f"1) Le dossier Config de RetailForce est d'abord copié dans :\n  {backup_dir}\n"
            "2) RetailForce est désinstallé (comme depuis le panneau de configuration).\n"
            f"3) Les dossiers suivants sont supprimés :\n{folders}\n\n"
            "Si la copie de Config échoue, rien n'est désinstallé.\n\nContinuer ?",
        ):
            return
        # Meme 2e securite que l'installation : code de 4 fleches aleatoires.
        if not self._arrow_combo_challenge():
            self._set_retailforce_status("Désinstallation annulée.", MUTED_TEXT)
            return
        if self.retailforce_uninstall_button:
            self.retailforce_uninstall_button.configure(state="disabled")
        self._set_retailforce_status("Désinstallation RetailForce...", ACCENT_BLUE)

        def on_progress(message):
            self.after(0, lambda m=message: self._set_retailforce_status(m, ACCENT_BLUE))

        def on_success(result):
            if self.retailforce_uninstall_button:
                self.retailforce_uninstall_button.configure(state="normal")
            if result.get("failed"):
                self._set_retailforce_status(
                    "Désinstallé, mais suppression incomplète : " + "; ".join(result["failed"]),
                    ERROR_COLOR,
                )
            else:
                saved = result.get("config_backup")
                self._set_retailforce_status(
                    "RetailForce désinstallé, dossiers supprimés."
                    + (f" Config sauvegardée dans {saved}" if saved else " (aucun dossier Config à sauvegarder)"),
                    OK_COLOR,
                )
            self.set_retailforce_version("Non installé")
            self.app.set_status("RetailForce désinstallé.", OK_COLOR)
            self.app.audit.log_action(
                "retailforce_uninstall",
                status="warning" if result.get("failed") else "success",
                details=result,
            )

        def on_error(error):
            if self.retailforce_uninstall_button:
                self.retailforce_uninstall_button.configure(state="normal")
            self._set_retailforce_status(f"Échec : {error}", ERROR_COLOR)
            self.app.audit.log_action("retailforce_uninstall", status="failure", error=str(error))

        self.app.run_task(
            "Désinstallation RetailForce",
            lambda: self.app.retailforce.uninstall(base, on_progress=on_progress),
            on_success=on_success,
            on_error=on_error,
            key="retailforce_uninstall",
        )

    def _set_retailforce_status(self, text, color):
        self.retailforce_status_var.set(text)
        if self.retailforce_status_label:
            self.retailforce_status_label.configure(fg=color)

    def set_retailforce_version(self, text):
        # Affichage neutre (pas de vert / rouge) de la version installee.
        self.retailforce_version_var.set(text)

    def show_bases_menu(self):
        # Menu deroulant listant toutes les bases Vega detectees lors du dernier
        # "Tout verifier" (self._detected_roots, alimente par _on_root_detected).
        # Choisir une base met a jour vega_root_var, qui est partagee avec
        # l'onglet Migration : la selection se propage donc a tout l'outil.
        roots = self._detected_roots or []
        entries = []
        current = self.vega_root_var.get().strip()
        for r in roots:
            root_path = str(r.get("root"))
            on_network = bool(r.get("on_network"))
            for base in (r.get("bases") or []):
                base_path = str(base["path"])
                label = f"{base['name']} ({root_path})"
                if on_network:
                    label += " [réseau]"
                entries.append({
                    "label": label,
                    "path": base_path,
                    "on_network": on_network,
                    "is_current": (base_path == current),
                })

        menu = tk.Menu(self, tearoff=0)
        if not entries:
            menu.add_command(
                label="Aucune base détectée (cliquez « Tout vérifier »)",
                state="disabled",
            )
        for entry in entries:
            label = ("✓ " + entry["label"]) if entry["is_current"] else entry["label"]
            state = "disabled" if entry["on_network"] else "normal"
            menu.add_command(
                label=label,
                command=lambda e=entry: self._select_home_base(e),
                state=state,
            )
        menu.add_separator()
        menu.add_command(label="Choisir un dossier...", command=self.choose_root_manually)
        if load_pinned_vega_root():
            menu.add_command(
                label="Revenir à la détection automatique",
                command=self.reset_root_to_auto,
            )
        try:
            x = self.home_bases_button.winfo_rootx()
            y = self.home_bases_button.winfo_rooty() + self.home_bases_button.winfo_height()
            menu.tk_popup(x, y)
        finally:
            menu.grab_release()

    def _select_home_base(self, entry):
        # Applique la base choisie a tout l'outil (vega_root_var partagee avec
        # Migration -> declenche la re-verification cote Migration via son trace).
        self.apply_vega_base(entry["path"], f"Base sélectionnée : {entry['label']}")

    # ---------- Choix manuel de la base Vega ----------

    def choose_root_manually(self):
        # Ouvre un selecteur de dossier. Accepte :
        #   - le dossier VegaCS/VegaHF (ou son BDD) : on liste ses bases, choix
        #     demande s'il y en a plusieurs ;
        #   - le dossier de la base elle-meme (ex. C:\VEGACS\BDD\MAIN).
        current = self.vega_root_var.get().strip()
        initial = current if current and Path(current).is_dir() else "C:\\"
        selected = filedialog.askdirectory(
            parent=self,
            title="Choisir le dossier VegaCS ou le dossier de la base (ex. BDD\\MAIN)",
            initialdir=initial,
        )
        if not selected:
            return
        try:
            info = resolve_vega_folder(selected)
        except OperationError as exc:
            self.set_root_status(str(exc), ERROR_COLOR)
            self.app.set_status("Dossier Vega non reconnu.", ERROR_COLOR)
            return
        except Exception as exc:
            self.set_root_status(f"Lecture du dossier impossible : {exc}", ERROR_COLOR)
            return

        bases = info.get("bases") or []
        if info["kind"] == "base":
            base_path = str(info["base"])
        elif not bases:
            self.set_root_status(
                f"Aucune base trouvée dans {info['install_root']}\\BDD. "
                "Choisissez directement le dossier de la base.",
                ERROR_COLOR,
            )
            return
        elif len(bases) == 1:
            base_path = str(bases[0]["path"])
        else:
            base_path = self._prompt_choice(
                "Choisir la base Vega",
                f"Plusieurs bases dans {info['install_root']}\\BDD.\nSélectionnez celle à utiliser :",
                [(b["name"], str(b["path"])) for b in bases],
            )
            if not base_path:
                return
        self.apply_vega_base(base_path, f"Choix manuel : base « {Path(base_path).name} » ({base_path})")

    def apply_vega_base(self, base_path, status_text):
        # Point unique pour fixer la base : StringVar partagee (Migration,
        # Nettoyage, Telechargement, Nomserve, audit), memorisation pour les
        # prochains lancements, et repertoire serveur de l'onglet HFSQL.
        base_path = str(base_path)
        self.vega_root_var.set(base_path)
        save_pinned_vega_root(base_path)
        self.set_root_status(status_text + " — mémorisé, utilisé par tout l'outil.", OK_COLOR)
        self.app.logger.info(f"Base Vega choisie : {base_path}")
        self._notify_hfsql_base(base_path)
        self.check_structure()

    def reset_root_to_auto(self):
        save_pinned_vega_root(None)
        self.app.logger.info("Base Vega : retour à la détection automatique.")
        self.detect_root()

    def _notify_hfsql_base(self, base_path):
        # L'onglet HFSQL est construit a la demande : s'il ne l'est pas encore,
        # il lira la base memorisee a sa construction.
        host = (getattr(self.app, "modules", None) or {}).get("hfsql")
        if host is None or getattr(host, "content", None) is None:
            return
        method = getattr(host.content, "follow_vega_base", None)
        if callable(method):
            try:
                method(base_path)
            except Exception:
                pass

    def _arrow_combo_challenge(self):
        # 2e confirmation : l'utilisateur doit reproduire au clavier une
        # combinaison aleatoire de 4 fleches. Empeche les clics accidentels
        # sur des operations destructives (reinstall RetailForce). Retourne
        # True si la combinaison est saisie correctement, False sinon.
        import random
        directions = [
            ("Up", "↑"),
            ("Down", "↓"),
            ("Left", "←"),
            ("Right", "→"),
        ]
        target = [random.choice(directions) for _ in range(4)]
        target_keys = [d[0] for d in target]
        target_symbols = [d[1] for d in target]

        result = {"value": False}
        progress = {"index": 0}

        dialog = tk.Toplevel(self)
        try:
            from ..resources import set_window_icon
            set_window_icon(dialog)
        except Exception:
            pass
        dialog.title("Confirmation finale")
        dialog.resizable(False, False)
        dialog.configure(bg=WINDOW_BG)
        dialog.transient(self.winfo_toplevel())

        host = tk.Frame(dialog, bg=WINDOW_BG, padx=20, pady=16)
        host.pack(fill="both", expand=True)

        tk.Label(
            host,
            text="Reproduisez la combinaison ci-dessous au clavier",
            bg=WINDOW_BG,
            font=("Tahoma", 10, "bold"),
            fg=ACCENT_BLUE,
        ).pack(anchor="w")
        tk.Label(
            host,
            text="(touches flèches du clavier — Échap pour annuler)",
            bg=WINDOW_BG,
            font=("Tahoma", 8),
            fg=MUTED_TEXT,
        ).pack(anchor="w", pady=(0, 12))

        # Affichage des 4 fleches cibles + indicateur de progression.
        arrows_frame = tk.Frame(host, bg=WINDOW_BG)
        arrows_frame.pack(pady=8)
        arrow_labels = []
        for symbol in target_symbols:
            lbl = tk.Label(
                arrows_frame,
                text=symbol,
                bg=WHITE_BG,
                fg="#000000",
                font=("Segoe UI Symbol", 28, "bold"),
                width=2,
                relief="ridge",
                bd=2,
                padx=8,
                pady=4,
            )
            lbl.pack(side="left", padx=4)
            arrow_labels.append(lbl)

        status_var = tk.StringVar(value="En attente...")
        status_label = tk.Label(
            host,
            textvariable=status_var,
            bg=WINDOW_BG,
            font=("Tahoma", 9),
            fg=MUTED_TEXT,
        )
        status_label.pack(pady=(14, 0))

        def reset_combo():
            progress["index"] = 0
            for lbl in arrow_labels:
                lbl.configure(bg=WHITE_BG, fg="#000000")
            status_var.set("Erreur. Recommencez.")
            status_label.configure(fg=ERROR_COLOR)

        def on_arrow(direction_name):
            if progress["index"] >= len(target_keys):
                return
            expected = target_keys[progress["index"]]
            if direction_name == expected:
                # Bonne touche : verdir et avancer.
                arrow_labels[progress["index"]].configure(bg=OK_COLOR, fg="white")
                progress["index"] += 1
                if progress["index"] == len(target_keys):
                    status_var.set("Combinaison validée.")
                    status_label.configure(fg=OK_COLOR)
                    result["value"] = True
                    dialog.after(500, dialog.destroy)
                else:
                    status_var.set(f"Bonne touche ({progress['index']}/{len(target_keys)})")
                    status_label.configure(fg=OK_COLOR)
            else:
                reset_combo()

        for direction_name, _symbol in directions:
            dialog.bind(f"<KeyPress-{direction_name}>",
                       lambda _e, d=direction_name: on_arrow(d))

        def cancel(_event=None):
            result["value"] = False
            dialog.destroy()

        dialog.protocol("WM_DELETE_WINDOW", cancel)
        dialog.bind("<Escape>", cancel)

        # Centre la fenetre sur l'app principale.
        dialog.update_idletasks()
        parent = self.winfo_toplevel()
        px, py = parent.winfo_rootx(), parent.winfo_rooty()
        pw, ph = parent.winfo_width(), parent.winfo_height()
        dw, dh = dialog.winfo_width(), dialog.winfo_height()
        dialog.geometry(f"+{px + max((pw - dw) // 2, 0)}+{py + max((ph - dh) // 2, 0)}")

        dialog.grab_set()
        dialog.focus_force()
        self.wait_window(dialog)
        return result["value"]
    def _status_row(self, parent, row, label, value, color):
        tk.Label(parent, text=label, bg=WINDOW_BG, font=("Tahoma", 9)).grid(
            row=row, column=0, sticky="w", pady=2
        )
        value_label = tk.Label(
            parent,
            text=value,
            bg=WINDOW_BG,
            fg=color,
            font=("Tahoma", 9, "bold"),
            anchor="w",
        )
        value_label.grid(row=row, column=1, sticky="w", padx=(10, 0), pady=2)
        return value_label

    def set_firewall_status(self, text, color):
        self.firewall_var.set(text)
        if self.firewall_label:
            self.firewall_label.configure(text=text, fg=color)

    def set_impressions_status(self, text, color):
        self.impressions_var.set(text)
        if self.impressions_label:
            self.impressions_label.configure(text=text, fg=color)

    def set_structure_status(self, text, color):
        self.structure_var.set(text)
        if self.structure_label:
            self.structure_label.configure(text=text, fg=color)

    def set_hfsql_status(self, text, color):
        self.hfsql_var.set(text)
        if self.hfsql_label:
            self.hfsql_label.configure(text=text, fg=color)

    def set_openfiles_status(self, text, color):
        self.openfiles_var.set(text)
        if self.openfiles_label:
            self.openfiles_label.configure(text=text, fg=color)

    def set_json_status(self, text, color):
        self.json_var.set(text)
        if self.json_label:
            self.json_label.configure(text=text, fg=color)

    def set_root_status(self, text, color):
        self.root_status_var.set(text)
        if self.root_status_label:
            self.root_status_label.configure(fg=color)

    # check_firewall / check_impressions / check_structure / check_hfsql / check_json
    # check_all / run_full_check / detect_root et leurs callbacks _on_*_checked
    # sont herites de HomeChecksMixin.

    def _propagate(self, module_key, method_name, data):
        # Forward le resultat d'un check a l'onglet correspondant pour synchroniser l'affichage.
        modules = getattr(self.app, "modules", None) or {}
        module = modules.get(module_key)
        if not module:
            return
        method = getattr(module, method_name, None)
        if callable(method):
            try:
                method(data)
            except Exception:
                pass

    def _set_migration_var(self, var_name, value):
        modules = getattr(self.app, "modules", None) or {}
        migration = modules.get("migration")
        if not migration:
            return
        var = getattr(migration, var_name, None)
        if var is not None:
            try:
                var.set(value)
            except Exception:
                pass

    def _prompt_choice(self, title, message, options):
        # Popup modal : liste de radio-boutons. Retourne la value choisie ou None si annule.
        if not options:
            return None
        result = {"value": None}
        dialog = tk.Toplevel(self)
        dialog.title(title)
        dialog.configure(bg=WINDOW_BG)
        dialog.transient(self.winfo_toplevel())
        dialog.resizable(False, False)
        try:
            from ..resources import set_window_icon
            set_window_icon(dialog)
        except Exception:
            pass

        host = tk.Frame(dialog, bg=WINDOW_BG, padx=16, pady=14)
        host.pack(fill="both", expand=True)
        host.columnconfigure(0, weight=1)

        tk.Label(
            host,
            text=message,
            bg=WINDOW_BG,
            justify="left",
            wraplength=420,
            font=("Tahoma", 9),
        ).grid(row=0, column=0, sticky="w")

        choice_var = tk.StringVar(value=options[0][1])
        choices_frame = tk.Frame(host, bg=WINDOW_BG)
        choices_frame.grid(row=1, column=0, sticky="w", pady=(10, 0))
        for label, value in options:
            tk.Radiobutton(
                choices_frame,
                text=label,
                variable=choice_var,
                value=value,
                bg=WINDOW_BG,
                activebackground=WINDOW_BG,
                anchor="w",
                font=("Tahoma", 9),
            ).pack(anchor="w")

        buttons = tk.Frame(host, bg=WINDOW_BG)
        buttons.grid(row=2, column=0, sticky="e", pady=(14, 0))

        def confirm():
            result["value"] = choice_var.get()
            dialog.destroy()

        def cancel():
            dialog.destroy()

        tool_button(buttons, text="Valider", command=confirm, width=12, anchor="center").pack(side="right", padx=(6, 0))
        tool_button(buttons, text="Annuler", command=cancel, width=12, anchor="center").pack(side="right")

        dialog.protocol("WM_DELETE_WINDOW", cancel)
        dialog.bind("<Escape>", lambda _e: cancel())
        dialog.bind("<Return>", lambda _e: confirm())

        dialog.update_idletasks()
        parent = self.winfo_toplevel()
        px, py = parent.winfo_rootx(), parent.winfo_rooty()
        pw, ph = parent.winfo_width(), parent.winfo_height()
        dw, dh = dialog.winfo_width(), dialog.winfo_height()
        dialog.geometry(f"+{px + max((pw - dw) // 2, 0)}+{py + max((ph - dh) // 2, 0)}")

        dialog.grab_set()
        dialog.focus_force()
        self.wait_window(dialog)
        return result["value"]

    def bind_root_var(self, shared_var):
        # Partage la StringVar de l'onglet Migration : edition synchronisee 2-way (lecture seule cote home).
        previous = self.vega_root_var.get()
        self.vega_root_var = shared_var
        if previous and not shared_var.get().strip():
            shared_var.set(previous)
        if self.root_value_label:
            self.root_value_label.configure(textvariable=shared_var)
        pinned = load_pinned_vega_root()
        if pinned:
            if shared_var.get().strip() != pinned:
                shared_var.set(pinned)
            self.set_root_status(
                f"Choix manuel mémorisé : base « {Path(pinned).name} ». "
                "« Bases ▾ » pour revenir à la détection automatique.",
                OK_COLOR,
            )

    def refresh(self):
        # Pas de check automatique : l'utilisateur clique sur "Tout vérifier" pour declencher.
        pass
