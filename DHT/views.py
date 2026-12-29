
# views.py
import csv
from django.shortcuts import render
from django.http import HttpResponse, HttpResponseBadRequest, JsonResponse
from django.utils import timezone
from .models import Dht11
from .models import Incident, Operateur
from .services import filter_mesures_by_dates
from .pdf_export import generate_incident_pdf
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST



from django.contrib.auth.decorators import login_required

ROLE_TO_ACK = {"TECH": 1, "MANAGER": 2, "CEO": 3}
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
        op = ops.get(role_key)
        entry = {
            "numero": n,
            "code": op_code,
            "role_key": role_key,
            "role_display": role_labels.get(role_key, role_key),
            "nom": _operator_display_name(op) or "Non renseigné",
            "message": message,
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

    mesures_qs = Dht11.objects.filter(dt__gte=incident.debut)
    if incident.fin is not None:
        mesures_qs = mesures_qs.filter(dt__lte=incident.fin)
    compteur = mesures_qs.count()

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
        "compteur": compteur,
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
        "last": last,
        "incident": incident_actif,
        "incident_data": incident_data,
        "history": _recent_history(),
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
    return render(request, "graph_temp.html")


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
    if not i.en_cours:
        return HttpResponseForbidden("Incident clôturé : acquittement impossible")
    n = ROLE_TO_ACK[profil.role]
    ack = f"ack{n}"
    msg = f"message{n}"
    if getattr(i, ack):
        return HttpResponseForbidden("Déjà acquitté")
    setattr(i, ack, True)
    setattr(i, msg, request.POST.get("message", ""))
    i.save(update_fields=[ack, msg])
    next_page = request.POST.get("next")
    if next_page == "dashboard":
        return redirect("dashboard")
    if next_page == "archivage":
        return redirect("archivage", pk=i.pk)
    return redirect("incidents")
