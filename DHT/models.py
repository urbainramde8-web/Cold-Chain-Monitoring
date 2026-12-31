from django.db import models
from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ValidationError

CACHE_KEY = "seuils_values"

class Seuils(models.Model):
    low_limit = models.IntegerField("Seuil bas", default=2)
    high_limit = models.IntegerField("Seuil haut", default=8)

    class Meta:
        verbose_name = "Seuils"
        verbose_name_plural = "Seuils"

    def clean(self):
        if self.low_limit >= self.high_limit:
            raise ValidationError("Le seuil bas doit être inférieur au seuil haut.")

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)
        cache.set(CACHE_KEY, (self.low_limit, self.high_limit), None)

    @classmethod
    def get_limits(cls):
        limits = cache.get(CACHE_KEY)
        if limits is None:
            obj, _ = cls.objects.get_or_create(pk=1)
            limits = (obj.low_limit, obj.high_limit)
            cache.set(CACHE_KEY, limits, None)
        return limits

class Device(models.Model):
    """Nœud capteur (ex. ESP8266 + DHT11) identifié par son device_id MQTT."""

    device_id = models.CharField("Identifiant capteur", max_length=100, unique=True)
    nom = models.CharField("Nom", max_length=150, blank=True, default="")
    derniere_reception = models.DateTimeField(
        "Dernière réception (UTC)",
        null=True,
        blank=True,
    )
    created_at = models.DateTimeField("Date de création", auto_now_add=True)

    class Meta:
        verbose_name = "Appareil"
        verbose_name_plural = "Appareils"

    def __str__(self):
        return f"{self.nom} ({self.device_id})" if self.nom else self.device_id


class Dht11(models.Model):
    device_id = models.CharField(max_length=100, blank=True, default="", db_index=True)
    temp = models.FloatField(null=True)
    hum = models.FloatField(null=True)
    dt = models.DateTimeField(auto_now_add=True, null=True)


class Incident(models.Model):
    debut = models.DateTimeField()
    fin = models.DateTimeField(null=True, blank=True)
    en_cours = models.BooleanField(default=True)
    temperature_min = models.FloatField()
    temperature_max = models.FloatField()
    ack1 = models.BooleanField(default=False)
    ack2 = models.BooleanField(default=False)
    ack3 = models.BooleanField(default=False)
    message1 = models.TextField(blank=True)
    message2 = models.TextField(blank=True)
    message3 = models.TextField(blank=True)
    duree = models.DurationField(null=True, blank=True)
    # Compteur de mesures hors seuil de l'incident en cours (initialisé à 1 à l'ouverture, remis à 0 à la clôture).
    compteur = models.PositiveIntegerField(default=0)
    # Dernier palier (rôle) déjà alerté pour éviter les doublons au sein d'un même niveau d'escalade.
    dernier_palier_alerte = models.CharField(max_length=10, blank=True, default="")

    def cloturer(self, instant):
        if self.en_cours:
            self.fin = instant
            self.duree = instant - self.debut
            self.en_cours = False
            self.compteur = 0
            self.save()


class Operateur(models.Model):
    class Role(models.TextChoices):
        TECH = "TECH", "Technical Fridge Manager"
        MANAGER = "MANAGER", "Fridge Manager"
        CEO = "CEO", "CEO"

    user = models.OneToOneField(settings.AUTH_USER_MODEL,
                                on_delete=models.CASCADE)
    role = models.CharField(max_length=10,
                            choices=Role.choices, unique=True)
    telephone = models.CharField(max_length=25)
    token_telegram = models.CharField(max_length=200, blank=True)
    chat_id_telegram = models.CharField(max_length=50, blank=True)

    def __str__(self):
        return self.user.username
