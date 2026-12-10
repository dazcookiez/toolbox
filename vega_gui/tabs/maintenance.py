import tkinter as tk
from tkinter import ttk

from vega_backend.maintenance import (
    DEFAULT_USER_ID,
    MaintenanceError,
    decode,
    generate_for_hours,
)

from ..theme import ACCENT_BLUE, ERROR_COLOR, MUTED_TEXT, OK_COLOR, WARN_COLOR, WHITE_BG, WINDOW_BG
from ..widgets import info_panel, tool_button


class MaintenanceTab(ttk.Frame):
    """Onglet « MDP Maintenance » : genere un mot de passe d'Identification
    Maintenance Vega (acces hotline), valable un nombre d'heures donne, a coller
    dans vega_support. Meme algorithme que l'outil Acces_Hotline."""

    def __init__(self, parent, app):
        super().__init__(parent, padding=14)
        self.app = app

        self.uid_var = tk.StringVar(value=str(DEFAULT_USER_ID))
        self.hours_var = tk.StringVar(value="4")
        self.result_var = tk.StringVar(value="")
        self.detail_var = tk.StringVar(value="")

        self.build_ui()

    def build_ui(self):
        self.columnconfigure(0, weight=1)

        info_panel(
            self,
            "Génère un mot de passe d'Identification Maintenance Vega (accès hotline), "
            "valable le nombre d'heures choisi. À coller dans la fenêtre de mot de passe de "
            "vega_support. Identifiant par défaut : 1040 (compte Micr'Oc).",
            wraplength=560,
        ).grid(row=0, column=0, sticky="ew", pady=(0, 10))

        form = tk.LabelFrame(self, text="Paramètres", padx=14, pady=12, bg=WINDOW_BG)
        form.grid(row=1, column=0, sticky="ew")
        form.columnconfigure(3, weight=1)

        tk.Label(form, text="Identifiant", bg=WINDOW_BG).grid(row=0, column=0, sticky="w")
        tk.Entry(form, textvariable=self.uid_var, width=10, justify="center").grid(
            row=0, column=1, sticky="w", padx=(8, 20)
        )
        tk.Label(form, text="Heures", bg=WINDOW_BG).grid(row=0, column=2, sticky="w")
        tk.Entry(form, textvariable=self.hours_var, width=8, justify="center").grid(
            row=0, column=3, sticky="w", padx=(8, 0)
        )

        actions = tk.Frame(form, bg=WINDOW_BG)
        actions.grid(row=1, column=0, columnspan=4, sticky="ew", pady=(14, 0))
        tool_button(
            actions,
            text="Générer",
            command=self.generate,
            image=self.app.icons.get("verifier"),
            width=14,
        ).pack(side="left")
        self.copy_button = tool_button(
            actions,
            text="Copier",
            command=self.copy,
            image=self.app.icons.get("notepad"),
            width=12,
            state="disabled",
        )
        self.copy_button.pack(side="left", padx=(8, 0))

        result_frame = tk.LabelFrame(self, text="Mot de passe", padx=14, pady=12, bg=WINDOW_BG)
        result_frame.grid(row=2, column=0, sticky="ew", pady=(10, 0))
        result_frame.columnconfigure(0, weight=1)

        self.result_entry = tk.Entry(
            result_frame,
            textvariable=self.result_var,
            font=("Consolas", 16, "bold"),
            fg=ACCENT_BLUE,
            bg=WHITE_BG,
            justify="center",
            state="readonly",
            readonlybackground=WHITE_BG,
            bd=2,
            relief="sunken",
        )
        self.result_entry.grid(row=0, column=0, sticky="ew", ipady=6)

        self.detail_label = tk.Label(
            result_frame,
            textvariable=self.detail_var,
            bg=WINDOW_BG,
            fg=MUTED_TEXT,
            font=("Tahoma", 9),
            anchor="w",
            justify="left",
            wraplength=540,
        )
        self.detail_label.grid(row=1, column=0, sticky="ew", pady=(8, 0))

    def _parse_uid(self):
        raw = self.uid_var.get().strip()
        try:
            return int(raw)
        except ValueError:
            raise MaintenanceError("Identifiant invalide (entier attendu).")

    def generate(self):
        try:
            uid = self._parse_uid()
            password, until = generate_for_hours(uid, self.hours_var.get().strip())
        except MaintenanceError as exc:
            self.result_var.set("")
            self.copy_button.configure(state="disabled")
            self.detail_var.set(str(exc))
            self.detail_label.configure(fg=ERROR_COLOR)
            self.app.set_status(str(exc), ERROR_COLOR)
            return
        self.result_var.set(password)
        self.copy_button.configure(state="normal")
        info = decode(password)
        local = until.astimezone()
        extra = ""
        if not (info and info.user_id == uid):
            extra = "  [vérification interne KO]"
        self.detail_var.set(
            f"Identifiant {uid}, valable jusqu'au {local.strftime('%d/%m/%Y à %H:%M')}.\n"
            "Convention vérifiée le 09/12/2026 contre de vrais MDP acceptés. "
            "Si refusé, utiliser Acces_Hotline." + extra
        )
        self.detail_label.configure(fg=MUTED_TEXT if not extra else WARN_COLOR)
        self.app.set_status("Mot de passe de maintenance généré.", OK_COLOR)
        try:
            self.app.audit.log_action(
                "maintenance_password_generated",
                status="info",
                details={"user_id": uid, "hours": self.hours_var.get().strip()},
            )
        except Exception:
            pass

    def copy(self):
        value = self.result_var.get()
        if not value:
            return
        try:
            self.clipboard_clear()
            self.clipboard_append(value)
            self.app.set_status("Mot de passe copié dans le presse-papiers.", OK_COLOR)
        except Exception as exc:
            self.app.set_status(f"Copie impossible : {exc}", ERROR_COLOR)
