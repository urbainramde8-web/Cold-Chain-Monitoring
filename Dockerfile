FROM python:3.12-slim

# Empêche la génération de .pyc et force l'envoi immédiat des logs vers stdout/stderr.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Utilisateur non-root dédié à l'exécution de Django/Gunicorn et du listener MQTT.
RUN addgroup --system appgroup \
    && adduser --system --ingroup appgroup --no-create-home appuser

# Copie préalable de requirements.txt pour profiter du cache des couches Docker.
COPY requirements.txt /app/
RUN pip install --no-cache-dir -r requirements.txt

# Copie du code source avec les droits de l'utilisateur non-root.
COPY --chown=appuser:appgroup . /app/

# Prépare le répertoire staticfiles avec les bons droits pour collectstatic
# (et initialise les permissions si un volume nommé vide y est monté).
RUN mkdir -p /app/staticfiles /app/models && chown appuser:appgroup /app/staticfiles /app/models

USER appuser

EXPOSE 8000

# Module WSGI défini dans projet/wsgi.py (DJANGO_SETTINGS_MODULE='projet.settings').
CMD ["gunicorn", "projet.wsgi:application", "--bind", "0.0.0.0:8000"]
