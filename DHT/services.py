from datetime import datetime, time, timedelta
import html
import json
import logging
import os

from django.conf import settings
from django.core import signing
from django.core.mail import send_mail
from django.urls import reverse
from django.utils import timezone

try:
    import telebot
    from telebot import types as telebot_types
except ImportError:
    telebot = None
    telebot_types = None

try:
    from pywebpush import WebPushException, webpush
except ImportError:
    WebPushException = None
    webpush = None

from .models import Incident, Operateur, PushSubscription, Seuils

logger = logging.getLogger(__name__)

# Sel et durée de validité des liens signés d'accusé de réception (7 jours)
ACK_TOKEN_SALT = "dht-incident-ack"
ACK_TOKEN_MAX_AGE = 7 * 24 * 3600

# Correspondance entre le rôle opérateur et le numéro d'acquittement (ack1..ack3)
ROLE_TO_ACK = {
    Operateur.Role.TECH: 1,
    Operateur.Role.MANAGER: 2,
    Operateur.Role.CEO: 3,
}


def verifier(valeur):
    low_limit, high_limit = Seuils.get_limits()
    if valeur < low_limit:
        return "trop bas"
    if valeur > high_limit:
        return "trop haut"
    return "ok"


def filter_mesures_by_dates(queryset, start_str=None, end_str=None):
    """Filtre un queryset Dht11 entre deux dates YYYY-MM-DD (inclusives)."""
    tz = timezone.get_current_timezone()
    start_date = None
    end_date = None

    if start_str:
        try:
            start_date = datetime.strptime(start_str.strip(), "%Y-%m-%d").date()
        except ValueError:
            raise ValueError("Format de date de début invalide (attendu : AAAA-MM-JJ).")

    if end_str:
        try:
            end_date = datetime.strptime(end_str.strip(), "%Y-%m-%d").date()
        except ValueError:
            raise ValueError("Format de date de fin invalide (attendu : AAAA-MM-JJ).")

    if start_date and end_date and start_date > end_date:
        raise ValueError("La date de début doit être antérieure ou égale à la date de fin.")

    if start_date:
        start_dt = timezone.make_aware(datetime.combine(start_date, time.min), tz)
        queryset = queryset.filter(dt__gte=start_dt)

    if end_date:
        end_exclusive = timezone.make_aware(datetime.combine(end_date + timedelta(days=1), time.min), tz)
        queryset = queryset.filter(dt__lt=end_exclusive)

    return queryset, start_date, end_date


def get_destinataire_selon_compteur(compteur):
    """Retourne le rôle à notifier selon la valeur du compteur d'incident.

    - compteur de 1 à 3 : Technical Fridge Manager (TECH)
    - compteur de 4 à 6 : Fridge Manager (MANAGER)
    - compteur > 6      : CEO (CEO)
    - compteur <= 0     : None
    """
    if compteur <= 0:
        return None
    if compteur <= 3:
        return Operateur.Role.TECH
    if compteur <= 6:
        return Operateur.Role.MANAGER
    return Operateur.Role.CEO


def get_operateur_par_role(role):
    """Retourne l'opérateur unique associé au rôle donné (ou None)."""
    if not role:
        return None
    return Operateur.objects.select_related("user").filter(role=role).first()


def get_ceo_telegram_token():
    """Récupère le token Telegram du bot du CEO sans jamais le coder en dur.

    Ordre de résolution :
    1. Champ `token_telegram` de l'opérateur ayant le rôle CEO ;
    2. Variables d'environnement `TELEGRAM_BOT_TOKEN` ou `TELEGRAM_TOKEN` ;
    3. Paramètre Django `settings.TELEGRAM_TOKEN`.
    """
    ceo = (
        Operateur.objects.filter(role=Operateur.Role.CEO)
        .exclude(token_telegram="")
        .first()
    )
    if ceo and ceo.token_telegram.strip():
        return ceo.token_telegram.strip()

    env_token = os.environ.get("TELEGRAM_BOT_TOKEN") or os.environ.get("TELEGRAM_TOKEN")
    if env_token and env_token.strip():
        return env_token.strip()

    return (getattr(settings, "TELEGRAM_TOKEN", "") or "").strip()


def generer_token_acquittement(incident, user, role):
    """Génère un token signé et horodaté pour accuser réception via e-mail/lien."""
    payload = {
        "incident_id": incident.pk,
        "user_id": user.pk,
        "role": role,
    }
    return signing.dumps(payload, salt=ACK_TOKEN_SALT)


def verifier_token_acquittement(token, max_age=ACK_TOKEN_MAX_AGE):
    """Vérifie et décode un token d'accusé de réception.

    Lève `signing.BadSignature` ou `signing.SignatureExpired` si invalide.
    """
    return signing.loads(token, salt=ACK_TOKEN_SALT, max_age=max_age)


def _get_site_base_url():
    return (
        getattr(settings, "SITE_URL", "")
        or os.environ.get("SITE_URL", "")
        or "http://127.0.0.1:8000"
    ).rstrip("/")


def construire_url_acquittement(incident, user, role):
    """Construit l'URL absolue d'accusé de réception pour un destinataire."""
    token = generer_token_acquittement(incident, user, role)
    path = reverse("ack_by_token", args=[token])
    return f"{_get_site_base_url()}{path}"


def construire_url_incident(incident):
    """Construit l'URL absolue de la page de l'alerte/incident."""
    return f"{_get_site_base_url()}{reverse('archivage', args=[incident.pk])}"


def construire_message_alerte(incident, mesure, role, ack_url=None):
    """Construit le texte d'alerte envoyé par e-mail et Telegram."""
    low_limit, high_limit = Seuils.get_limits()
    role_label = dict(Operateur.Role.choices).get(role, role)
    tz = timezone.get_current_timezone()
    instant = mesure.dt or timezone.now()
    instant_str = timezone.localtime(instant, tz).strftime("%d/%m/%Y %H:%M:%S")

    lignes = [
        f"ALERTE CHAÎNE DU FROID — Incident #{incident.pk}",
        f"Niveau d'escalade : {role_label} (compteur : {incident.compteur})",
        f"Date/Heure : {instant_str}",
        f"Température actuelle : {mesure.temp} °C (seuils : {low_limit} °C à {high_limit} °C)",
    ]
    if mesure.hum is not None:
        lignes.append(f"Humidité actuelle : {mesure.hum} %")
    lignes.append(
        f"Extrêmes de l'incident : min {incident.temperature_min} °C / max {incident.temperature_max} °C"
    )
    if ack_url:
        lignes.append("")
        lignes.append(f"Accuser réception : {ack_url}")
    return "\n".join(lignes)


def _get_operateur_pour_user(user):
    """Retourne l'objet Operateur associé à `user` (ou None)."""
    if user is None:
        return None
    try:
        return user.operateur
    except Operateur.DoesNotExist:
        return Operateur.objects.filter(user=user).first()


def _construire_bouton_ack_telegram(incident_id, role):
    """Construit le bouton inline Telegram via `telebot.types` (callback_data <= 64 octets)."""
    if telebot_types is None:
        return None
    markup = telebot_types.InlineKeyboardMarkup()
    markup.add(
        telebot_types.InlineKeyboardButton(
            text="✅ Accuser réception",
            callback_data=f"ack:{incident_id}:{role}",
        )
    )
    return markup


def _creer_bot_telegram(token):
    """Instancie un client `telebot.TeleBot` non-threadé pour les envois ponctuels."""
    if telebot is None:
        raise RuntimeError(
            "La bibliothèque 'pyTelegramBotAPI' (telebot) n'est pas installée."
        )
    return telebot.TeleBot(token, threaded=False)


def envoyer_email(user, message, subject=None, ack_url=None):
    """Envoie une alerte par e-mail à `user.email`.

    Ne lève jamais d'exception afin de ne pas interrompre `traiter_mesure`.
    """
    destinataire = (getattr(user, "email", "") or "").strip()
    if not destinataire:
        logger.warning(
            "Impossible d'envoyer l'e-mail : aucune adresse e-mail pour l'utilisateur %s.",
            user,
        )
        return False

    sujet = subject or "[Alerte Chaîne du Froid] Incident détecté"
    expediteur = (
        getattr(settings, "DEFAULT_FROM_EMAIL", None)
        or getattr(settings, "EMAIL_HOST_USER", None)
        or "noreply@coldchain.local"
    )

    html_message = None
    if ack_url:
        escaped_msg = html.escape(message).replace("\n", "<br>")
        escaped_url = html.escape(ack_url, quote=True)
        html_message = (
            f"<div style=\"font-family: sans-serif; line-height: 1.5;\">"
            f"<p>{escaped_msg}</p>"
            f"<p style=\"margin-top: 16px;\">"
            f"<a href=\"{escaped_url}\" style=\"display: inline-block; padding: 10px 18px; "
            f"background: #0d6efd; color: #ffffff; text-decoration: none; "
            f"border-radius: 6px; font-weight: bold;\">Accuser réception</a>"
            f"</p></div>"
        )

    try:
        send_mail(
            subject=sujet,
            message=message,
            from_email=expediteur,
            recipient_list=[destinataire],
            fail_silently=False,
            html_message=html_message,
        )
        return True
    except Exception:
        logger.exception(
            "Échec d'envoi de l'e-mail d'alerte à %s (%s).",
            user,
            destinataire,
        )
        return False


def envoyer_telegram(user, message, token=None, reply_markup=None):
    """Envoie une alerte Telegram via `telebot` au `chat_id_telegram` de l'utilisateur.

    Utilise systématiquement le token du bot du CEO pour tous les destinataires.
    Ne lève jamais d'exception afin de ne pas interrompre `traiter_mesure`.
    """
    operateur = _get_operateur_pour_user(user)
    chat_id = (getattr(operateur, "chat_id_telegram", "") or "").strip() if operateur else ""
    if not chat_id:
        logger.warning(
            "Impossible d'envoyer le message Telegram : aucun chat_id_telegram pour l'utilisateur %s.",
            user,
        )
        return False

    bot_token = (token if token is not None else get_ceo_telegram_token()).strip()
    if not bot_token:
        logger.warning(
            "Impossible d'envoyer le message Telegram à %s : token du bot CEO non configuré.",
            user,
        )
        return False

    try:
        bot = _creer_bot_telegram(bot_token)
        kwargs = {}
        if reply_markup is not None:
            kwargs["reply_markup"] = reply_markup
        bot.send_message(chat_id, message, **kwargs)
        return True
    except Exception as exc:
        logger.error(
            "Échec d'envoi Telegram à %s (chat_id=%s) : %s",
            user,
            chat_id,
            exc,
        )
        return False


def repondre_callback_telegram(callback_query_id, text, token=None):
    """Acquitte le clic sur un bouton inline Telegram via `telebot`."""
    bot_token = (token if token is not None else get_ceo_telegram_token()).strip()
    if not bot_token or not callback_query_id:
        return False
    try:
        bot = _creer_bot_telegram(bot_token)
        bot.answer_callback_query(callback_query_id, text=text, show_alert=False)
        return True
    except Exception:
        logger.exception(
            "Échec de answer_callback_query Telegram (callback_query_id=%s).",
            callback_query_id,
        )
        return False


def envoyer_push(user, title, body, url, ack_url=None, tag=None):
    """Envoie une notification Web Push à tous les abonnements de `user`.

    - Lit les clés VAPID et l'e-mail admin depuis `django.conf.settings`.
    - Supprime automatiquement un abonnement sur réponse HTTP 404 ou 410.
    - Journalise les autres erreurs sans jamais interrompre le traitement.
    - Retourne le nombre de notifications envoyées avec succès.
    """
    if webpush is None:
        logger.warning(
            "Impossible d'envoyer la notification Web Push : 'pywebpush' n'est pas installé."
        )
        return 0

    private_key = (getattr(settings, "VAPID_PRIVATE_KEY", "") or "").strip()
    admin_email = (getattr(settings, "VAPID_ADMIN_EMAIL", "") or "").strip()
    if not private_key or not admin_email:
        logger.warning(
            "Impossible d'envoyer la notification Web Push à %s : clés VAPID ou VAPID_ADMIN_EMAIL non configurés.",
            user,
        )
        return 0

    subscriptions = list(PushSubscription.objects.filter(user=user))
    if not subscriptions:
        return 0

    sub_claim = (
        admin_email
        if admin_email.startswith(("mailto:", "https://"))
        else f"mailto:{admin_email}"
    )
    payload = {
        "title": title,
        "body": body,
        "url": url,
    }
    if ack_url:
        payload["ack_url"] = ack_url
    if tag:
        payload["tag"] = tag
    data = json.dumps(payload)

    sent_count = 0
    for sub in subscriptions:
        subscription_info = {
            "endpoint": sub.endpoint,
            "keys": {
                "p256dh": sub.p256dh,
                "auth": sub.auth,
            },
        }
        try:
            webpush(
                subscription_info=subscription_info,
                data=data,
                vapid_private_key=private_key,
                vapid_claims={"sub": sub_claim},
            )
            sent_count += 1
        except Exception as exc:
            response = getattr(exc, "response", None)
            status_code = getattr(response, "status_code", None)
            if status_code in (404, 410):
                logger.info(
                    "Abonnement Web Push #%s de %s expiré (HTTP %s) : suppression.",
                    sub.pk,
                    user,
                    status_code,
                )
                sub.delete()
            else:
                logger.error(
                    "Échec d'envoi Web Push (abonnement #%s, utilisateur %s, statut=%s) : %s",
                    sub.pk,
                    user,
                    status_code,
                    exc,
                )
    return sent_count


def enregistrer_acquittement(incident, role, message="", user=None):
    """Enregistre l'accusé de réception d'un rôle sur un incident en cours.

    Retourne un tuple `(ok: bool, detail: str)`.
    """
    if not incident.en_cours:
        return False, "Incident clôturé : acquittement impossible"

    ack_num = ROLE_TO_ACK.get(role)
    if ack_num is None:
        return False, "Rôle non autorisé pour l'acquittement"

    ack_field = f"ack{ack_num}"
    msg_field = f"message{ack_num}"
    at_field = f"ack{ack_num}_at"
    by_field = f"ack{ack_num}_by"
    if getattr(incident, ack_field):
        return False, "Déjà acquitté"

    setattr(incident, ack_field, True)
    setattr(incident, msg_field, message)
    setattr(incident, at_field, timezone.now())
    update_fields = [ack_field, msg_field, at_field]
    if user is not None:
        setattr(incident, by_field, user)
        update_fields.append(by_field)
    incident.save(update_fields=update_fields)
    return True, "Acquittement enregistré"


def notifier_escalade(incident, mesure, role):
    """Notifie l'opérateur du rôle par e-mail, Telegram (bot CEO) et Web Push."""
    operateur = get_operateur_par_role(role)
    if operateur is None:
        logger.warning(
            "Aucun opérateur trouvé pour le rôle %s (incident #%s).",
            role,
            incident.pk,
        )
        return

    ceo_token = get_ceo_telegram_token()
    role_label = dict(Operateur.Role.choices).get(role, role)
    low_limit, high_limit = Seuils.get_limits()
    sujet = f"[Alerte Chaîne du Froid] Incident #{incident.pk} — {role_label} (compteur {incident.compteur})"
    ack_url = construire_url_acquittement(incident, operateur.user, role)
    incident_url = construire_url_incident(incident)
    message = construire_message_alerte(incident, mesure, role, ack_url=ack_url)
    reply_markup = _construire_bouton_ack_telegram(incident.pk, role)
    push_body = (
        f"Température : {mesure.temp} °C (seuils : {low_limit}–{high_limit} °C) · "
        f"{role_label} (compteur {incident.compteur})"
    )

    envoyer_email(operateur.user, message, subject=sujet, ack_url=ack_url)
    envoyer_telegram(operateur.user, message, token=ceo_token, reply_markup=reply_markup)
    envoyer_push(
        operateur.user,
        title=sujet,
        body=push_body,
        url=incident_url,
        ack_url=ack_url,
        tag=f"incident-{incident.pk}",
    )


def traiter_mesure(mesure):
    """Traite une nouvelle mesure, gère le cycle de vie de l'incident et l'escalade.

    Choix anti-doublon : une seule alerte est envoyée **par palier d'escalade et par
    incident** (grâce à `Incident.dernier_palier_alerte`), soit :
    - à `compteur == 1` pour le Technical Fridge Manager (palier TECH : 1 à 3) ;
    - à `compteur == 4` pour le Fridge Manager (palier MANAGER : 4 à 6) ;
    - à `compteur == 7` pour le CEO (palier CEO : > 6).
    Ce choix évite le spam à chaque mesure dans un même palier tout en garantissant
    l'escalade dès le franchissement du seuil suivant.
    """
    t = mesure.temp
    if t is None:
        return

    low_limit, high_limit = Seuils.get_limits()

    incident = Incident.objects.filter(en_cours=True).first()
    if t < low_limit or t > high_limit:
        if incident is None:
            incident = Incident.objects.create(
                debut=mesure.dt,
                temperature_min=t,
                temperature_max=t,
                compteur=1,
                dernier_palier_alerte="",
            )
        else:
            incident.temperature_min = min(incident.temperature_min, t)
            incident.temperature_max = max(incident.temperature_max, t)
            incident.compteur += 1
            incident.save()

        role = get_destinataire_selon_compteur(incident.compteur)
        if role and incident.dernier_palier_alerte != role:
            incident.dernier_palier_alerte = role
            incident.save(update_fields=["dernier_palier_alerte"])
            notifier_escalade(incident, mesure, role)
    elif incident is not None:
        # La clôture remet automatiquement `compteur` à 0.
        incident.cloturer(mesure.dt)
