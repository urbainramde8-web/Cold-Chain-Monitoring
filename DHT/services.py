from datetime import datetime, time, timedelta
from django.utils import timezone
from .models import Incident
from .models import Seuils

def verifier(valeur):
    seuils = Seuils.load()
    if valeur < seuils.low_limit:
        return "trop bas"
    if valeur > seuils.high_limit:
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


def traiter_mesure(mesure):
    t = mesure.temp
    if t is None:
        return

    low_limit, high_limit = Seuils.get_limits()

    i = Incident.objects.filter(en_cours=True).first()
    if t < low_limit or t > high_limit:
        if i is None:
            Incident.objects.create(
                debut=mesure.dt,
                temperature_min=t,
                temperature_max=t,
            )
        else:
            i.temperature_min = min(i.temperature_min, t)
            i.temperature_max = max(i.temperature_max, t)
            i.save()
    elif i is not None:
        i.cloturer(mesure.dt)