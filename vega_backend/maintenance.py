"""Generateur de mot de passe de maintenance Vega (Identification Maintenance Vega).

Port Python du generateur verifie du projet DEDGE (classe C# `Maintenance`,
`scripts/src/Core.cs`), lui-meme portage de `MaintenanceDecoder` de
`CryptoTools.dll` (retro-ingenierie 2026-09-17). Produit le meme mot de passe
que l'outil Acces_Hotline : identifiant utilisateur + date d'expiration ->
chiffre de Vigenere -> chiffre de controle -> substitution de lettres ->
inversion.

Convention du chiffre de controle (verifiee le 09/12/2026 contre de vrais mots
de passe acceptes par le vega_support en production) : convention ORIGINALE
d'Acces_Hotline (on double les chiffres aux positions impaires en partant de la
droite du corps). La convention « Luhn standard » (positions paires) que
`crypto_tools.py` avait adoptee est desormais REFUSEE par vega_support. Si une
future mise a jour Vega rechange la regle, se rabattre sur Acces_Hotline.

Aucun secret n'est stocke : tout est deterministe a partir de l'identifiant et
de l'expiration (seule la substitution finale est aleatoire, purement cosmetique
et reversible).
"""
import random
from datetime import datetime, timedelta, timezone

# Table de substitution : chiffre d (0-9) -> un des 5 caracteres de Enc[d].
_ENC = ("ANiEQ", "VPzTw", "KsCBh", "cSqGa", "kyjpd", "FuHUx", "JDLfe", "moYXM", "vRrbt", "gWnOZ")
_VIG = (7, 2, 5, 8, 1)
_USER_ID_OFFSET = 1234
_REF_DATE = datetime(2023, 7, 14, 12, 13, 5, tzinfo=timezone.utc)
_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)

# Plage d'identifiant utilisable : combined (= uid + 1234) doit tenir sur 4
# chiffres (1000-9999), donc uid de 0 a 8765. Compte Micr'Oc par defaut = 1040.
DEFAULT_USER_ID = 1040
MIN_USER_ID = 0
MAX_USER_ID = 9999 - _USER_ID_OFFSET  # 8765


class MaintenanceError(ValueError):
    """Entree invalide (identifiant hors plage, heures invalides, etc.)."""


def _ref_epoch_seconds():
    return (_REF_DATE - _EPOCH).total_seconds()


def _dec_map():
    m = {}
    for d in range(10):
        for c in _ENC[d]:
            m[c] = d
    return m


def _check_digit(body):
    # Chiffre de controle sur le CORPS (avant ajout), convention ORIGINALE
    # Acces_Hotline : doubler les chiffres aux positions impaires en partant de
    # la droite. C'est ce que le vega_support actuel accepte (verifie le
    # 09/12/2026). Voir l'en-tete du module.
    total = 0
    for i in range(len(body)):
        n = int(body[len(body) - 1 - i])
        if i % 2 == 1:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return str((10 - total % 10) % 10)


def generate(user_id, valid_until_utc, _rng=random):
    """Genere un mot de passe de maintenance pour `user_id`, valable jusqu'a
    `valid_until_utc` (datetime, UTC de preference). Leve MaintenanceError si
    l'identifiant est hors plage."""
    user_id = int(user_id)
    combined = user_id + _USER_ID_OFFSET
    if combined < 1000 or combined > 9999:
        raise MaintenanceError(
            f"Identifiant hors plage ({MIN_USER_ID}-{MAX_USER_ID})."
        )
    if valid_until_utc.tzinfo is None:
        valid_until_utc = valid_until_utc.replace(tzinfo=timezone.utc)
    cs = str(combined)
    offset = int((valid_until_utc - _EPOCH).total_seconds() - _ref_epoch_seconds())
    digits = cs[:2] + str(offset) + cs[2:]
    vg = "".join(str((int(digits[i]) + _VIG[i % 5]) % 10) for i in range(len(digits)))
    d = vg + _check_digit(vg)
    sub = "".join(_rng.choice(_ENC[int(ch)]) for ch in d)
    return sub[::-1]


class MaintInfo:
    def __init__(self, user_id, expiry_utc):
        self.user_id = user_id
        self.expiry_utc = expiry_utc

    @property
    def valid(self):
        return datetime.now(timezone.utc) <= self.expiry_utc


def decode(password):
    """Decode un mot de passe de maintenance. Retourne un MaintInfo, ou None si
    le mot de passe est malforme / ne respecte pas la convention attendue (la
    meme que vega_support refuserait)."""
    if not password:
        return None
    m = _dec_map()
    rev = password[::-1]
    try:
        dg = "".join(str(m[c]) for c in rev)
    except KeyError:
        return None
    if len(dg) < 1:
        return None
    body, chk = dg[:-1], dg[-1]
    if _check_digit(body) != chk:  # refuse ce que vega_support refuserait
        return None
    s = body
    vg = "".join(str((int(s[i]) - _VIG[i % 5]) % 10) for i in range(len(s)))
    if len(vg) < 5:
        return None
    first2, last2, middle = vg[:2], vg[-2:], vg[2:-2]
    try:
        off = int(middle)
    except ValueError:
        return None
    uid = int(first2 + last2) - _USER_ID_OFFSET
    if uid < 0:
        uid = 0
    exp = _EPOCH + timedelta(seconds=_ref_epoch_seconds() + off)
    return MaintInfo(uid, exp)


def generate_for_hours(user_id, hours):
    """Variante pratique : valable `hours` heures a partir de maintenant."""
    hours = float(hours)
    if hours <= 0:
        raise MaintenanceError("Nombre d'heures invalide.")
    until = datetime.now(timezone.utc) + timedelta(hours=hours)
    return generate(user_id, until), until
