# Cold Chain Monitoring Web App
Développé par Ramdé Urbain et Betane Hafsa. 
Suppervié par Pr. El Moussati Ai

Application web de surveillance de la chaîne du froid, développée avec **Django**. Elle collecte les mesures de température et d'humidité, les affiche en temps réel, prévoit la température à court terme et alerte les opérateurs en cas d'incident.

![Capture du dashboard](docs/images/dashboard.png)

## Table des matières
- [Description](#description)
- [Fonctionnalités](#fonctionnalités)
- [Rôles et permissions](#rôles-et-permissions)
- [Architecture](#architecture)
- [Prérequis](#prérequis)
- [Installation](#installation)
- [Configuration](#configuration)
- [Utilisation](#utilisation)
- [Graphique de température et prévision](#graphique-de-température-et-prévision)
- [Graphique et historique d'humidité](#graphique-et-historique-dhumidité)
- [Suivi et archivage des incidents](#suivi-et-archivage-des-incidents)
- [API d'acquisition des données](#api-dacquisition-des-données)
- [Acquisition MQTT](#acquisition-mqtt)
- [Déploiement avec Docker](#déploiement-avec-docker)
- [Notifications Web Push](#notifications-web-push)
- [Tests](#tests)
- [Structure du projet](#structure-du-projet)
- [Contribuer](#contribuer)
- [Licence](#licence)
- [Contact](#contact)

## Description

Cette application permet de superviser des enceintes réfrigérées (réfrigérateurs, chambres froides) afin de garantir le respect des températures de conservation. Les capteurs envoient leurs mesures au serveur par requêtes HTTP. L'application détecte les dépassements de seuils, notifie les opérateurs et conserve l'historique des incidents.

## Fonctionnalités

- Acquisition des données par requêtes HTTP (température et humidité).
- Graphes de température (avec seuils min/max et prévision à +2 heures) et d'humidité (avec filtre par dates et export CSV) accessibles depuis le dashboard.
- Dashboard avec :
  - l'en-tête affichant l'utilisateur connecté et son rôle, le statut `En direct`, les boutons `Notifications actives`, `Mode nuit` / `Mode jour` et `Déconnexion` ;
  - la température et l'humidité actuelles (avec âge de la mesure et accès au graphique) ;
  - la prévision de la température à +2 heures (avec sélecteur `default` et alerte de dépassement prévu) ;
  - le panneau d'incident en cours (numéro, âge, températures max/min, compteur, cases d'acquittement `ACK 1` à `ACK 3` et zone de commentaires) ;
  - un accès rapide vers l'archivage des incidents.
- Seuils de température modifiables par un administrateur.
- Alertes par e-mail, Telegram et notification web push.
- Accusé de réception d'une alerte par l'opérateur connecté, par e-mail, Telegram ou web push.
- Historique et archivage des incidents avec :
  - la liste des incidents (compteurs d'incidents ouverts et clôturés, état et date de début) ;
  - la fiche détaillée d'archivage par incident (durée, dates de début et de fin, températures minimale et maximale, suivi des acquittements, export en PDF et impression) ;
  - l'identité de la personne qui a vu l'alerte et l'a acquittée.
- Gestion des utilisateurs et des rôles.

## Rôles et permissions

| Rôle | Droits principaux |
|---|---|
| Technical Fridge Manager | Consulte le dashboard,  acquitte les alertes, consulte l'historique  |
| Fridge Manager | Consulte le dashboard, acquitte les alertes, consulte l'historique |
| CEO | Consulte le dashboard et l'historique des incidents,acquitte les alertes |
| Administrateur | Gère les utilisateurs et les rôles, modifie les seuils |

> Adaptez ce tableau aux droits réellement implémentés.

## Architecture

- **Backend** : Django (Python)
- **Base de données** : SQLite pour le developpement (PostgreSQL pour la production)
- **Acquisition** : endpoint HTTP recevant les mesures des capteurs
- **Notifications** : SMTP (e-mail), Telegram Bot API, Web Push (VAPID)
- **Graphes** : Chart.js 
- **Prévision** : modèle de prévision à +2 h (à préciser : régression linéaire, ARIMA, etc.)

## Prérequis

- Python 3.10 ou plus
- pip et virtualenv
- PostgreSQL (recommandé en production)
- Un bot Telegram (créé via @BotFather)
- Un serveur SMTP
- Des clés VAPID pour le web push

## Installation

```bash
# 1. Cloner le dépôt
git clone https://github.com/utilisateur/cold-chain-monitoring.git
cd cold-chain-monitoring

# 2. Créer et activer l'environnement virtuel
python -m venv venv
source venv/bin/activate        # Windows : venv\Scripts\activate

# 3. Installer les dépendances
pip install -r requirements.txt

# 4. Configurer les variables d'environnement
cp .env.example .env
# puis éditer .env

# 5. Appliquer les migrations
python manage.py migrate

# 6. Créer le super-utilisateur (administrateur)
python manage.py createsuperuser

# 7. Lancer le serveur
python manage.py runserver
```

L'application est accessible sur http://127.0.0.1:8000.

## Configuration

Exemple de fichier `.env` :

```env
DEBUG=True
SECRET_KEY=changez-moi
ALLOWED_HOSTS=127.0.0.1,localhost

DATABASE_NAME=coldchain
DATABASE_USERNAME=changez-moi
DATABASE_PASSWORD=changez-moi
DATABASE_HOST=db
DATABASE_PORT=5432

# E-mail
EMAIL_HOST=smtp.example.com
EMAIL_PORT=587
EMAIL_HOST_USER=alerts@example.com
EMAIL_HOST_PASSWORD=motdepasse

# Telegram
TELEGRAM_BOT_TOKEN=123456:ABC-DEF...

# Web Push (VAPID)
VAPID_PUBLIC_KEY=...
VAPID_PRIVATE_KEY=...
VAPID_ADMIN_EMAIL=admin@example.com

# Seuils par défaut (°C)
TEMP_MIN_DEFAULT=2
TEMP_MAX_DEFAULT=8
```

Ne commitez jamais le fichier `.env`. Ajoutez-le à `.gitignore`.

## Utilisation

### 1. Connexion
Connectez-vous avec votre compte. Les fonctions affichées dépendent de votre rôle.

### 2. Dashboard
Le dashboard affiche :
- dans la barre supérieure : le nom et le rôle de l'utilisateur connecté, les boutons **Notifications actives** et **Mode nuit** / **Mode jour**, l'indicateur **En direct** et le bouton **Déconnexion** ;
- la carte **Prévision à +2 h** (avec le sélecteur `default`) et, en cas d'alerte, un encadré signalant un dépassement prévu (délai, durée estimée dans l'horizon de 2 h et température extrême prévue) ;
- les cartes **TEMPÉRATURE** et **HUMIDITÉ** indiquant la mesure actuelle, son âge et un bouton **Voir le graphique** ouvrant la page du graphique correspondant ;
- la carte **Archivage des incidents** (*Consulter l'historique*) donnant accès à l'historique des incidents ;
- le panneau de suivi d'incident (carte rouge **Incident en cours** avec son numéro lorsqu'un incident est actif, ou verte s'il n'y a aucun incident), regroupant l'**Âge de l'incident**, **Temp max**, **Temp min**, **Compteur**, les trois cases **ACK 1**, **ACK 2**, **ACK 3** et la section **COMMENTAIRES**.

![Capture du dashboard en mode nuit](docs/images/dashboad2.png)

*Dashboard en mode nuit (bouton `Mode jour` dans l'en-tête) affichant le badge de rôle `Technical Fridge Manager`, la prévision à +2 h, les cartes Température et Humidité avec boutons « Voir le graphique », l'accès à l'archivage des incidents et le panneau de l'incident en cours `#17`.*

### 3. Modifier les seuils de température
Ouvrez **Paramètres → Seuils** (réservé au Technical Fridge Manager), saisissez les valeurs minimale et maximale, puis enregistrez.

### 4. Accuser réception d'une alerte
Quand une alerte est déclenchée, elle est envoyée par e-mail, Telegram et notification web push. L'opérateur connecté peut accuser réception :
- depuis le lien ou le bouton du message e-mail ;
- depuis le bouton du message Telegram ;
- depuis la notification web push ou le dashboard.

L'accusé de réception enregistre l'opérateur et l'heure.

### 5. Historique des incidents
Depuis le dashboard, cliquez sur **Archivage des incidents → Consulter l'historique** (page *Incidents Cold Chain*), puis cliquez sur le numéro d'un incident pour ouvrir sa fiche d'archivage complète (voir la section [Suivi et archivage des incidents](#suivi-et-archivage-des-incidents)). Pour chaque incident, vous voyez :
- la date et l'heure de début et de fin ;
- la **durée** ;
- la température **maximale** et **minimale** atteintes ;
- le suivi des acquittements (`0 / 3 acquittements`) et la liste des opérateurs qui ont **vu** l'alerte et **accusé réception**.

### 6. Administration (administrateur)
Ouvrez **Administration → Utilisateurs** pour créer, modifier ou désactiver des comptes et leur attribuer un rôle.

## Graphique de température et prévision

Accessible depuis le bouton **Voir le graphique** de la carte **TEMPÉRATURE** du dashboard, cette vue présente l'évolution de la température et sa prévision à +2 heures :
- un bandeau d'alerte en haut de page lorsqu'un dépassement est prévu (délai, durée estimée dans l'horizon de 2 h et température extrême prévue) ;
- le compteur de mesures affichées ;
- la courbe **Température (°C)** avec infobulle horodatée au survol ;
- les lignes horizontales de référence **Seuil max** et **Seuil min** ;
- la zone surlignée à partir du repère **Maintenant** avec la courbe en pointillés **Prévision (°C)**.

![Graphique de température avec prévision](docs/images/graphtempavecprediction.png)

*Courbe de température avec affichage des seuils (`Seuil max`, `Seuil min`), infobulle détaillée au survol et projection `Prévision (°C)` après le repère `Maintenant`.*

## Graphique et historique d'humidité

Accessible depuis le bouton **Voir le graphique** de la carte **HUMIDITÉ** du dashboard, la page **Historique Humidité** propose un bouton **← Retour au dashboard** ainsi que le bouton **Mode nuit** :
- un filtre par plage de dates (**Date de début**, **Date de fin**, boutons **Filtrer** et **Réinitialiser**) ;
- un bouton **Exporter CSV** pour télécharger les données ;
- le compteur de mesures affichées ;
- le graphique en courbe **Humidité (%)**.

![Graphique d'historique d'humidité](docs/images/graphhumidite.png)

*Page Historique Humidité avec filtrage par dates, export CSV, compteur de mesures et courbe d'évolution de l'humidité (`%`).*

## Suivi et archivage des incidents

### Liste des incidents (`Incidents Cold Chain`)
Accessible depuis la carte **Archivage des incidents** du dashboard, cette page affiche les boutons **← Retour au dashboard** et **Mode nuit**, le rôle de l'opérateur connecté ainsi que :
- deux cartes de synthèse : **Incidents ouverts** et **Incidents clôturés** ;
- un tableau listant chaque incident avec son **Numéro d'incident** cliquable (`#17`, `#16`, etc.), son **État** (*En cours* ou *Clôturé*) et sa **Date de début**.

![Liste des incidents Cold Chain](docs/images/archibage.png)

*Page Incidents Cold Chain affichant les compteurs d'incidents ouverts/clôturés et le tableau des incidents avec accès à la fiche d'archivage de chaque incident.*

### Fiche détaillée d'archivage d'un incident
En cliquant sur un numéro d'incident, vous accédez à sa fiche d'archivage détaillée (**COLD CHAIN MONITORING — ARCHIVAGE**), dotée des boutons **← Retour aux incidents**, **Exporter en PDF**, **Imprimer** et **Mode nuit** :
- les badges d'état (**En cours**) et de suivi (**0 / 3 acquittements**) ;
- la section **INFORMATIONS GÉNÉRALES** : numéro de l'incident, durée, date de début et date de fin ;
- la section **TEMPÉRATURES ENREGISTRÉES** : **TEMPÉRATURE MIN** et **TEMPÉRATURE MAX**.

![Fiche détaillée d'archivage d'un incident](docs/images/archivage2.png)

*Fiche détaillée de l'incident `#17` présentant les informations générales, les températures minimale et maximale enregistrées, le suivi des acquittements et les actions d'export PDF et d'impression.*

## API d'acquisition des données

Les capteurs envoient leurs mesures par requête HTTP POST.

```http
POST /api/post/
Content-Type: application/json
Authorization: Token <DEVICE_TOKEN>

{
  "temp": 5.4,
  "hum": 62.1,
}
```

Exemple avec curl :

```bash
curl -X POST http://127.0.0.1:8000/api/measurements/ \
  -H "Content-Type: application/json" \
  -H "Authorization: Token <DEVICE_TOKEN>" \
  -d '{"device_id":"fridge-01","temperature":5.4,"humidity":62.1}'
```

Réponse attendue : `201 Created`.

> Adaptez l'URL, le format et le mode d'authentification à votre implémentation.

## Acquisition MQTT

En complément de l'endpoint HTTP (`POST /api/post`), la commande Django `mqtt_listener`
écoute les mesures publiées en QoS 0 par les nœuds **ESP8266 + DHT11** sur un broker
**Mosquitto** et appelle la même fonction métier `DHT.services.traiter_mesure`.

### 1. Installer Mosquitto

- **Ubuntu / Debian** :
  ```bash
  sudo apt update && sudo apt install -y mosquitto mosquitto-clients
  sudo systemctl enable --now mosquitto
  ```
- **macOS (Homebrew)** :
  ```bash
  brew install mosquitto
  brew services start mosquitto
  ```
- **Windows** : installer Eclipse Mosquitto depuis [mosquitto.org/download](https://mosquitto.org/download/),
  puis démarrer le service `Mosquitto Broker` (ou exécuter `mosquitto -v` dans un terminal).

### 2. Configurer les variables d'environnement

Copiez `.env.example` vers `.env` et renseignez les paramètres MQTT :

```env
MQTT_HOST=localhost
MQTT_PORT=1883
MQTT_USER=
MQTT_PASSWORD=
MQTT_TOPIC=sensors/+/dht11
MQTT_USE_TLS=False
```

| Variable | Défaut | Description |
|---|---|---|
| `MQTT_HOST` | *(obligatoire)* | Adresse IP ou nom d'hôte du broker Mosquitto |
| `MQTT_PORT` | `1883` | Port TCP du broker |
| `MQTT_USER` | *(vide)* | Nom d'utilisateur MQTT (optionnel) |
| `MQTT_PASSWORD` | *(vide)* | Mot de passe MQTT (optionnel) |
| `MQTT_TOPIC` | `sensors/+/dht11` | Filtre de topic d'abonnement |
| `MQTT_USE_TLS` | `False` | Active TLS si `True` |

### 3. Lancer le listener MQTT

Dans un processus séparé du serveur web Django :

```bash
python manage.py migrate
python manage.py mqtt_listener
```

Comportement clé :
- Le `device_id` est extrait du **2e segment** du topic (`sensors/<device_id>/dht11`).
- L'horodatage enregistré correspond à l'**heure de réception du serveur en UTC**.
- Les payloads invalides (JSON invalide, champ manquant/non numérique, température hors `[-40, 80]` °C, humidité hors `[0, 100]` %) sont ignorés et journalisés sans arrêter le listener.
- Un `device_id` inconnu déclenche un log `WARNING` et crée automatiquement l'enregistrement `Device` (avec suivi de `derniere_reception` pour détecter ultérieurement un capteur silencieux).
- Le topic de commande LED `devices/<device_id>/cmd/led` (`ON` / `OFF`) est réservé et non utilisé par ce listener.

### 4. Tester avec `mosquitto_pub`

```bash
mosquitto_pub -h localhost -t sensors/esp8266-001/dht11 \
  -m '{"temperature":5.4,"humidity":62.1}'
```

## Déploiement avec Docker

La stack Docker Compose (`compose.yml`) orchestre quatre services :
- `db` : PostgreSQL 17 (avec volume persistant et healthcheck) ;
- `mosquitto` : broker Eclipse Mosquitto 2 (port `1883`, authentification obligatoire) ;
- `web` : application Django servie par Gunicorn (port `8000`, fichiers statiques via WhiteNoise) ;
- `mqtt_listener` : worker Django exécutant `python manage.py mqtt_listener`.

### 1. Prérequis

- Docker Engine et Docker Compose v2 (`docker compose version`).
- Port TCP `1883` accessible sur le réseau local pour les capteurs ESP8266 (et port `8000` pour l'interface web).

### 2. Créer et configurer `.env`

```bash
cp .env.example .env
# Windows (PowerShell) : Copy-Item .env.example .env
```

Ouvrez `.env` et remplacez toutes les valeurs factices (`changez-moi`) :
- `SECRET_KEY` : générez une clé aléatoire robuste (ex. `python -c "import secrets; print(secrets.token_urlsafe(50))"`) ;
- `DEBUG` : laissez `False` en production ;
- `ALLOWED_HOSTS` et `CSRF_TRUSTED_ORIGINS` : ajoutez votre domaine ou IP ;
- `DATABASE_NAME`, `DATABASE_USERNAME`, `DATABASE_PASSWORD` (gardez `DATABASE_HOST=db`) ;
- `MQTT_USER`, `MQTT_PASSWORD` (gardez `MQTT_HOST=mosquitto`) ;
- identifiants SMTP, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_WEBHOOK_SECRET` et clés VAPID si utilisés.

Ne commitez **jamais** le fichier `.env`.

### 3. Créer le fichier de mots de passe Mosquitto

`mosquitto/config/mosquitto.conf` désactive l'accès anonyme (`allow_anonymous false`) et attend le fichier `mosquitto/config/passwd`. Créez-le **avant** le premier démarrage :

- **Via Docker (sans installer Mosquitto sur l'hôte)** :
  ```bash
  # Crée le fichier et ajoute l'utilisateur MQTT (saisie du mot de passe interactive)
  docker run --rm -it \
    -v "${PWD}/mosquitto/config:/mosquitto/config" \
    eclipse-mosquitto:2 \
    mosquitto_passwd -c /mosquitto/config/passwd <MQTT_USER>
  ```
  Sur Windows PowerShell, remplacez `\` par `` ` `` et mettez tout sur une ligne si besoin. Pour ajouter un autre compte (ex. un capteur ESP8266 dédié), retirez l'option `-c` afin de ne pas écraser le fichier existant.

- **Avec `mosquitto_passwd` installé localement** :
  ```bash
  mosquitto_passwd -c mosquitto/config/passwd <MQTT_USER>
  ```

Vérifiez que `MQTT_USER` et `MQTT_PASSWORD` dans `.env` correspondent aux identifiants enregistrés, et ne commitez **jamais** `mosquitto/config/passwd`.

### 4. Construire et démarrer les services

```bash
docker compose up -d --build
```

Le service `web` attend que PostgreSQL soit sain (`service_healthy`), exécute automatiquement `python manage.py migrate --noinput`, puis lance Gunicorn sur `0.0.0.0:8000`.

### 5. Collecter les fichiers statiques et créer le super-utilisateur

```bash
# Collecter les fichiers statiques (servis par WhiteNoise)
docker compose exec web python manage.py collectstatic --noinput

# Créer le compte administrateur Django
docker compose exec web python manage.py createsuperuser
```

### 6. Vérification et journaux

```bash
docker compose ps
docker compose logs -f web
docker compose logs -f mqtt_listener
docker compose logs -f mosquitto
```

## Notifications Web Push

En complément de l'e-mail et de Telegram, `notifier_escalade` envoie des notifications Web Push
aux mêmes destinataires (Technical Fridge Manager, Fridge Manager, CEO) à l'aide de `pywebpush`.
Chaque notification ouvre la page de l'incident (`/incidents/<id>/archivage/`) et propose une
action **« Accuser réception »**.

### 1. Générer les clés VAPID (hors dépôt)

`py-vapid` sert uniquement à générer la paire de clés et n'est pas requis au runtime :

```bash
pip install py-vapid
vapid --gen
```

La commande génère `private_key.pem` et `public_key.pem` (et peut afficher les clés encodées avec
`vapid --gen --applicationServerKey`).

> **Sécurité :** ne commitez **jamais** les fichiers `*.pem` (ils sont exclus par `.gitignore`).
> Stockez uniquement les clés réelles dans votre fichier `.env` local ou dans votre gestionnaire de secrets.

### 2. Configurer les variables d'environnement

Renseignez les trois variables dans `.env` (valeurs factices uniquement dans `.env.example`) :

```env
VAPID_PUBLIC_KEY=changez-moi
VAPID_PRIVATE_KEY=changez-moi
VAPID_ADMIN_EMAIL=admin@example.com
```

- `VAPID_PUBLIC_KEY` : clé publique au format base64url (exposée au dashboard pour `PushManager.subscribe()`).
- `VAPID_PRIVATE_KEY` : clé privée VAPID (ou chemin vers `private_key.pem` non versionné).
- `VAPID_ADMIN_EMAIL` : adresse e-mail de contact (préfixée automatiquement par `mailto:` si nécessaire).

### 3. Prérequis navigateur / HTTPS

- **Production** : **HTTPS obligatoire** (les Service Workers et l'API Push sont désactivés en HTTP).
- **Développement local** : `http://localhost:8000` et `http://127.0.0.1:8000` sont acceptés comme contextes sécurisés.
- Sur un navigateur sans support Web Push, le bouton reste automatiquement masqué sans erreur JavaScript.

### 4. Procédure de test manuel

1. Appliquez les migrations (`python manage.py migrate`) et démarrez l'application avec les clés VAPID configurées dans `.env`.
2. Connectez-vous au dashboard avec un compte ayant un profil `Operateur` (`TECH`, `MANAGER` ou `CEO`).
3. Cliquez sur **« Activer les notifications »** dans la barre supérieure et acceptez la permission dans le navigateur.
   - Vérifiez dans l'admin Django que l'entrée `PushSubscription` a bien été créée pour votre utilisateur.
4. Déclenchez une mesure hors seuil (ou appelez `envoyer_push` depuis le shell Django) pour le rôle correspondant :
   - la notification apparaît avec le titre, le détail et l'action **« Accuser réception »** ;
   - cliquer sur la notification ouvre `/incidents/<id>/archivage/` où l'opérateur connecté peut accuser réception (utilisateur et horodatage enregistrés) ;
   - cliquer sur **« Accuser réception »** ouvre directement le formulaire d'acquittement.
5. Cliquez sur **« Notifications actives »** sur le dashboard pour vérifier le désabonnement (`POST /push/unsubscribe/`).

## Tests

```bash
python manage.py test
```

## Structure du projet
