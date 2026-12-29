# Cold Chain Monitoring Web App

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
- [API d'acquisition des données](#api-dacquisition-des-données)
- [Tests](#tests)
- [Structure du projet](#structure-du-projet)
- [Contribuer](#contribuer)
- [Licence](#licence)
- [Contact](#contact)

## Description

Cette application permet de superviser des enceintes réfrigérées (réfrigérateurs, chambres froides) afin de garantir le respect des températures de conservation. Les capteurs envoient leurs mesures au serveur par requêtes HTTP. L'application détecte les dépassements de seuils, notifie les opérateurs et conserve l'historique des incidents.

## Fonctionnalités

- Acquisition des données par requêtes HTTP (température et humidité).
- Graphes de température et d'humidité.
- Dashboard avec :
  - la température et l'humidité actuelles ;
  - la prévision de la température à +2 heures ;
  - une carte indiquant s'il y a un incident ou non.
- Seuils de température modifiables par un administrateur.
- Alertes par e-mail, Telegram et notification web push.
- Accusé de réception d'une alerte par l'opérateur connecté, par e-mail, Telegram ou web push.
- Historique des incidents avec :
  - la température maximale et minimale de l'incident ;
  - la durée de l'incident ;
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

DATABASE_URL=postgres://user:password@localhost:5432/coldchain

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
- la température et l'humidité actuelles ;
- la prévision de température à +2 heures ;
- la carte d'état : **verte** s'il n'y a aucun incident, **rouge** s'il y en a un en cours ;
- les graphes d'évolution de la température et de l'humidité.

### 3. Modifier les seuils de température
Ouvrez **Paramètres → Seuils** (réservé au Technical Fridge Manager), saisissez les valeurs minimale et maximale, puis enregistrez.

### 4. Accuser réception d'une alerte
Quand une alerte est déclenchée, elle est envoyée par e-mail, Telegram et notification web push. L'opérateur connecté peut accuser réception :
- depuis le lien ou le bouton du message e-mail ;
- depuis le bouton du message Telegram ;
- depuis la notification web push ou le dashboard.

L'accusé de réception enregistre l'opérateur et l'heure.

### 5. Historique des incidents
Ouvrez **Incidents → Historique**. Pour chaque incident, vous voyez :
- la date et l'heure de début et de fin ;
- la **durée** ;
- la température **maximale** et **minimale** atteintes ;
- la liste des opérateurs qui ont **vu** l'alerte et **accusé réception**.

### 6. Administration (administrateur)
Ouvrez **Administration → Utilisateurs** pour créer, modifier ou désactiver des comptes et leur attribuer un rôle.

## API d'acquisition des données

Les capteurs envoient leurs mesures par requête HTTP POST.

```http
POST /api/measurements/
Content-Type: application/json
Authorization: Token <DEVICE_TOKEN>

{
  "device_id": "fridge-01",
  "temperature": 5.4,
  "humidity": 62.1,
  "timestamp": "2026-12-29T10:15:00Z"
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

## Tests

```bash
python manage.py test
```

## Structure du projet
