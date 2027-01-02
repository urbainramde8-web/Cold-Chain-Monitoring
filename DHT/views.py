
# views.py
import csv
import hmac
import json
import os
from pathlib import Path
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import signing
from django.shortcuts import render
from django.http import HttpResponse, HttpResponseBadRequest, JsonResponse
from django.utils import timezone
from .models import Dht11
from .forecast_api import known_devices
from .models import Incident, Operateur, PushSubscription
from .services import (
    ROLE_TO_ACK,
    enregistrer_acquittement,
    filter_mesures_by_dates,
    repondre_callback_telegram,
    verifier_token_acquittement,
)
from .pdf_export import generate_incident_pdf
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST



from django.contrib.auth.decorators import login_required

ACK_LABELS = {
    1: ("OP1", "TECH"),
    2: ("OP2", "MANAGER"),
    3: ("OP3", "CEO"),
}


def _operator_display_name(op):
    if op is None:
        return None
    return op.user.get_full_name() or op.user.username


def _format_duration(duree):
    if duree is None:
        return "Non terminée"
    total_seconds = max(0, int(duree.total_seconds()))
    days, rem = divmod(total_seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, seconds = divmod(rem, 60)
    parts = []
    if days:
        parts.append(f"{days} j")
    if hours or days:
        parts.append(f"{hours} h")
    if minutes or hours or days:
        parts.append(f"{minutes} min")
    parts.append(f"{seconds} s")
    return " ".join(parts)


def _build_incident_archive_context(incident, profil=None):
    tz = timezone.get_current_timezone()
    debut_str = timezone.localtime(incident.debut, tz).strftime("%d/%m/%Y %H:%M:%S")
    fin_str = (
        timezone.localtime(incident.fin, tz).strftime("%d/%m/%Y %H:%M:%S")
        if incident.fin is not None
        else None
    )

    ops = {
        op.role: op
        for op in Operateur.objects.select_related("user").all()
    }
    role_labels = dict(Operateur.Role.choices)

    operateurs_acquittes = []
    operateurs_en_attente = []
    for n, (op_code, role_key) in ACK_LABELS.items():
        acquitte = bool(getattr(incident, f"ack{n}"))
        message = (getattr(incident, f"message{n}") or "").strip()
        ack_at = getattr(incident, f"ack{n}_at", None)
        ack_by = getattr(incident, f"ack{n}_by", None)
        op = ops.get(role_key)
        nom = (
            (ack_by.get_full_name() or ack_by.username)
            if ack_by is not None
            else (_operator_display_name(op) or "Non renseigné")
        )
        entry = {
            "numero": n,
            "code": op_code,
            "role_key": role_key,
            "role_display": role_labels.get(role_key, role_key),
            "nom": nom,
            "message": message,
            "ack_at_str": timezone.localtime(ack_at, tz).strftime("%d/%m/%Y %H:%M:%S") if ack_at else None,
        }
        if acquitte:
            operateurs_acquittes.append(entry)
        else:
            operateurs_en_attente.append(entry)

    deja_acquitte = False
    peut_acquitter = False
    if profil is not None:
        ack_num = ROLE_TO_ACK.get(profil.role)
        if ack_num:
            deja_acquitte = bool(getattr(incident, f"ack{ack_num}"))
            peut_acquitter = incident.en_cours and not deja_acquitte

    return {
        "incident": incident,
        "profil": profil,
        "debut_str": debut_str,
        "fin_str": fin_str,
        "duree_str": _format_duration(incident.duree),
        "operateurs_acquittes": operateurs_acquittes,
        "operateurs_en_attente": operateurs_en_attente,
        "nb_acquittements": len(operateurs_acquittes),
        "deja_acquitte": deja_acquitte,
        "peut_acquitter": peut_acquitter,
    }


def _serialize_incident(incident, profil=None):
    if incident is None:
        return None
    ops = {
        op.role: op
        for op in Operateur.objects.select_related("user").all()
    }
    commentaires = []
    for n, (op_code, role_key) in ACK_LABELS.items():
        msg = (getattr(incident, f"message{n}") or "").strip()
        if msg:
            op = ops.get(role_key)
            author = _operator_display_name(op)
            label = f"{op_code} ({author})" if author else f"{op_code} ({role_key})"
            commentaires.append({
                "numero": n,
                "auteur": label,
                "message": msg,
            })

    deja_acquitte = False
    if profil is not None:
        n = ROLE_TO_ACK.get(profil.role)
        if n:
            deja_acquitte = bool(getattr(incident, f"ack{n}"))

    return {
        "id": incident.id,
        "en_cours": incident.en_cours,
        "debut": incident.debut.isoformat(),
        "temperature_min": incident.temperature_min,
        "temperature_max": incident.temperature_max,
        "compteur": incident.compteur,
        "ack1": incident.ack1,
        "ack2": incident.ack2,
        "ack3": incident.ack3,
        "deja_acquitte": deja_acquitte,
        "commentaires": commentaires,
    }


def _recent_history(limit=20):
    rows = list(Dht11.objects.order_by('-dt').values('temp', 'hum', 'dt')[:limit])
    rows.reverse()
    return [
        {
            "temp": r["temp"],
            "hum": r["hum"],
            "dt": r["dt"].isoformat() if r["dt"] else None,
        }
        for r in rows
    ]


@login_required
@never_cache
def dashboard(request):
    profil = Operateur.objects.filter(user=request.user).first()
    last = Dht11.objects.order_by('-dt').values('temp', 'hum', 'dt').first()
    incident_actif = Incident.objects.filter(en_cours=True).order_by('-debut').first()
    incident_data = _serialize_incident(incident_actif, profil)
    return render(request, "dashboard.html", {
        "profil": profil,
        "devices": known_devices(),
        "last": last,
        "incident": incident_actif,
        "incident_data": incident_data,
        "history": _recent_history(),
        "vapid_public_key": getattr(settings, "VAPID_PUBLIC_KEY", ""),
    })

@login_required
@never_cache
def latest_json(request):
    # Fournit la dernière mesure, l'historique récent et l'incident actif en JSON
    last = Dht11.objects.order_by('-dt').values('temp', 'hum', 'dt').first()
    if not last:
        return JsonResponse({"detail": "no data"}, status=404)
    profil = Operateur.objects.filter(user=request.user).first()
    incident_actif = Incident.objects.filter(en_cours=True).order_by('-debut').first()
    return JsonResponse({
        "temperature": last["temp"],
        "humidity":    last["hum"],
        "timestamp":   last["dt"].isoformat() if last["dt"] else None,
        "history":     _recent_history(),
        "incident":    _serialize_incident(incident_actif, profil),
    })

@login_required
def graph_temp(request):
    return render(request, "graph_temp.html", {"devices": known_devices()})


@login_required
def graph_hum(request):
    return render(request, "graph_hum.html")


@login_required
@never_cache
def export_csv(request):
    metric = (request.GET.get("metric") or "all").strip().lower()
    if metric not in ("temp", "hum", "all"):
        return HttpResponseBadRequest("Type d'export invalide.")

    start_str = request.GET.get("start")
    end_str = request.GET.get("end")
    try:
        qs, start_date, end_date = filter_mesures_by_dates(
            Dht11.objects.order_by("dt"), start_str, end_str
        )
    except ValueError as exc:
        return HttpResponseBadRequest(str(exc))

    prefix = {"temp": "temperature", "hum": "humidite", "all": "mesures"}[metric]
    if start_date and end_date:
        filename = f"{prefix}_{start_date.isoformat()}_{end_date.isoformat()}.csv"
    elif start_date:
        filename = f"{prefix}_depuis_{start_date.isoformat()}.csv"
    elif end_date:
        filename = f"{prefix}_jusquau_{end_date.isoformat()}.csv"
    else:
        filename = f"{prefix}_complet.csv"

    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    response.write("\ufeff")

    writer = csv.writer(response)
    if metric == "temp":
        writer.writerow(["Date/Heure", "Température (°C)"])
    elif metric == "hum":
        writer.writerow(["Date/Heure", "Humidité (%)"])
    else:
        writer.writerow(["Date/Heure", "Température (°C)", "Humidité (%)"])

    tz = timezone.get_current_timezone()
    for row in qs.values("dt", "temp", "hum"):
        dt_str = timezone.localtime(row["dt"], tz).strftime("%Y-%m-%d %H:%M:%S") if row["dt"] else ""
        if metric == "temp":
            writer.writerow([dt_str, "" if row["temp"] is None else row["temp"]])
        elif metric == "hum":
            writer.writerow([dt_str, "" if row["hum"] is None else row["hum"]])
        else:
            writer.writerow([
                dt_str,
                "" if row["temp"] is None else row["temp"],
                "" if row["hum"] is None else row["hum"],
            ])

    return response

@login_required
@never_cache
def incidents(request):
    profil = Operateur.objects.filter(user=request.user).first()
    if profil is None:
        return HttpResponseForbidden("Profil requis")
    incidents_list = list(Incident.objects.order_by("-debut"))
    incidents_ouverts = Incident.objects.filter(en_cours=True).count()
    incidents_clotures = Incident.objects.filter(en_cours=False).count()
    return render(request, "incidents.html", {
        "incidents": incidents_list,
        "profil": profil,
        "incidents_ouverts": incidents_ouverts,
        "incidents_clotures": incidents_clotures,
    })


@login_required
@never_cache
def archivage(request, pk):
    profil = Operateur.objects.filter(user=request.user).first()
    if profil is None:
        return HttpResponseForbidden("Profil requis")
    incident = get_object_or_404(Incident, pk=pk)
    context = _build_incident_archive_context(incident, profil)
    return render(request, "archivage.html", context)


@login_required
@never_cache
def incident_pdf(request, pk):
    profil = Operateur.objects.filter(user=request.user).first()
    if profil is None:
        return HttpResponseForbidden("Profil requis")
    incident = get_object_or_404(Incident, pk=pk)
    context = _build_incident_archive_context(incident, profil)
    pdf_bytes = generate_incident_pdf(context)
    response = HttpResponse(pdf_bytes, content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="incident_{incident.id}.pdf"'
    return response


@login_required
@require_POST
def acquitter(request, pk):
    profil = Operateur.objects.filter(user=request.user).first()
    if profil is None:
        return HttpResponseForbidden("Profil requis")
    i = get_object_or_404(Incident, pk=pk)
    ok, detail = enregistrer_acquittement(
        i,
        profil.role,
        message=request.POST.get("message", ""),
        user=request.user,
    )
    if not ok:
        return HttpResponseForbidden(detail)
    next_page = request.POST.get("next")
    if next_page == "dashboard":
        return redirect("dashboard")
    if next_page == "archivage":
        return redirect("archivage", pk=i.pk)
    return redirect("incidents")


def ack_by_token(request, token):
    """Permet d'accuser réception d'un incident depuis un lien signé (e-mail ou Telegram)."""
    try:
        payload = verifier_token_acquittement(token)
        incident_id = int(payload["incident_id"])
        role = payload["role"]
        user_id = payload.get("user_id")
    except (signing.BadSignature, signing.SignatureExpired, KeyError, TypeError, ValueError):
        return HttpResponseBadRequest("Lien d'accusé de réception invalide ou expiré.")

    if role not in ROLE_TO_ACK:
        return HttpResponseBadRequest("Rôle invalide.")

    incident = get_object_or_404(Incident, pk=incident_id)
    User = get_user_model()
    user = User.objects.filter(pk=user_id).first() if user_id is not None else None
    user_label = (user.get_full_name() or user.username) if user else role
    role_label = dict(Operateur.Role.choices).get(role, role)
    ack_num = ROLE_TO_ACK[role]
    deja_acquitte = bool(getattr(incident, f"ack{ack_num}"))

    context = {
        "incident": incident,
        "role_label": role_label,
        "user_label": user_label,
        "deja_acquitte": deja_acquitte,
        "confirmation": None,
        "erreur": None,
    }

    if request.method == "POST":
        commentaire = (request.POST.get("message") or "").strip()
        if not commentaire:
            commentaire = f"Acquitté via lien d'alerte ({user_label})."
        ok, detail = enregistrer_acquittement(incident, role, message=commentaire, user=user)
        if ok:
            context["deja_acquitte"] = True
            context["confirmation"] = "Votre accusé de réception a bien été enregistré."
        else:
            context["erreur"] = detail
            status_code = 403 if not incident.en_cours else 200
            return render(request, "ack_email.html", context, status=status_code)

    return render(request, "ack_email.html", context)


@csrf_exempt
@require_POST
def telegram_webhook(request):
    """Webhook Telegram traitant le bouton inline « Accuser réception »."""
    webhook_secret = (
        getattr(settings, "TELEGRAM_WEBHOOK_SECRET", "")
        or os.environ.get("TELEGRAM_WEBHOOK_SECRET", "")
    ).strip()
    if webhook_secret:
        header_secret = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
        if not hmac.compare_digest(header_secret, webhook_secret):
            return JsonResponse({"ok": False, "detail": "Secret webhook invalide"}, status=403)

    try:
        update = json.loads(request.body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({"ok": False, "detail": "JSON invalide"}, status=400)

    callback_query = update.get("callback_query")
    if not callback_query:
        return JsonResponse({"ok": True, "ignored": True})

    callback_id = callback_query.get("id")
    data = (callback_query.get("data") or "").strip()
    parts = data.split(":")
    if len(parts) != 3 or parts[0] != "ack":
        return JsonResponse({"ok": True, "ignored": True})

    try:
        incident_id = int(parts[1])
    except ValueError:
        repondre_callback_telegram(callback_id, "Identifiant d'incident invalide.")
        return JsonResponse({"ok": False, "detail": "Identifiant d'incident invalide"}, status=400)

    role = parts[2]
    if role not in ROLE_TO_ACK:
        repondre_callback_telegram(callback_id, "Rôle invalide.")
        return JsonResponse({"ok": False, "detail": "Rôle invalide"}, status=400)

    sender = callback_query.get("from") or {}
    chat = (callback_query.get("message") or {}).get("chat") or {}
    chat_id = sender.get("id") or chat.get("id")
    if chat_id is None:
        repondre_callback_telegram(callback_id, "Utilisateur Telegram non identifié.")
        return JsonResponse({"ok": False, "detail": "Utilisateur non identifié"}, status=403)

    operateur = (
        Operateur.objects.select_related("user")
        .filter(chat_id_telegram=str(chat_id), role=role)
        .first()
    )
    if operateur is None:
        repondre_callback_telegram(callback_id, "Action non autorisée pour ce compte.")
        return JsonResponse({"ok": False, "detail": "Non autorisé"}, status=403)

    incident = Incident.objects.filter(pk=incident_id).first()
    if incident is None:
        repondre_callback_telegram(callback_id, "Incident introuvable.")
        return JsonResponse({"ok": False, "detail": "Incident introuvable"}, status=404)

    display_name = _operator_display_name(operateur)
    ok, detail = enregistrer_acquittement(
        incident,
        role,
        message=f"Acquitté via Telegram ({display_name}).",
        user=operateur.user,
    )
    repondre_callback_telegram(callback_id, "✅ Incident acquitté." if ok else detail)
    return JsonResponse({"ok": ok, "detail": detail})


@never_cache
def service_worker(request):
    """Sert le service worker Web Push à la racine (`/sw.js`) pour une portée `/`."""
    sw_path = Path(settings.BASE_DIR) / "static" / "js" / "sw.js"
    if not sw_path.is_file():
        return HttpResponse("// Service worker introuvable", content_type="application/javascript", status=404)
    response = HttpResponse(
        sw_path.read_text(encoding="utf-8"),
        content_type="application/javascript; charset=utf-8",
    )
    response["Service-Worker-Allowed"] = "/"
    return response


@login_required
@require_POST
def push_subscribe(request):
    """Enregistre ou met à jour l'abonnement Web Push de l'utilisateur connecté."""
    try:
        payload = json.loads(request.body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({"ok": False, "detail": "JSON invalide"}, status=400)

    if not isinstance(payload, dict):
        return JsonResponse({"ok": False, "detail": "Objet JSON attendu"}, status=400)

    endpoint = (payload.get("endpoint") or "").strip()
    keys = payload.get("keys") if isinstance(payload.get("keys"), dict) else {}
    p256dh = (keys.get("p256dh") or payload.get("p256dh") or "").strip()
    auth = (keys.get("auth") or payload.get("auth") or "").strip()

    if not endpoint or not endpoint.startswith(("https://", "http://")):
        return JsonResponse({"ok": False, "detail": "Endpoint invalide"}, status=400)
    if len(endpoint) > 1000:
        return JsonResponse({"ok": False, "detail": "Endpoint trop long"}, status=400)
    if not p256dh or not auth:
        return JsonResponse({"ok": False, "detail": "Clés p256dh et auth requises"}, status=400)

    _, created = PushSubscription.objects.update_or_create(
        endpoint=endpoint,
        defaults={
            "user": request.user,
            "p256dh": p256dh,
            "auth": auth,
        },
    )
    return JsonResponse({"ok": True, "created": created}, status=201 if created else 200)


@login_required
@require_POST
def push_unsubscribe(request):
    """Supprime l'abonnement Web Push correspondant pour l'utilisateur connecté."""
    try:
        payload = json.loads(request.body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({"ok": False, "detail": "JSON invalide"}, status=400)

    if not isinstance(payload, dict):
        return JsonResponse({"ok": False, "detail": "Objet JSON attendu"}, status=400)

    endpoint = (payload.get("endpoint") or "").strip()
    if not endpoint:
        return JsonResponse({"ok": False, "detail": "Endpoint requis"}, status=400)

    deleted_count, _ = PushSubscription.objects.filter(
        user=request.user,
        endpoint=endpoint,
    ).delete()
    return JsonResponse({"ok": True, "deleted": deleted_count > 0})
