from datetime import timedelta
import json
from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import IntegrityError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import Dht11, Incident, Operateur, PushSubscription, Seuils
from .services import (
    envoyer_email,
    envoyer_push,
    envoyer_telegram,
    generer_token_acquittement,
    get_ceo_telegram_token,
    get_destinataire_selon_compteur,
    traiter_mesure,
)

User = get_user_model()


class IncidentArchivageTests(TestCase):
    def setUp(self):
        self.user_tech = User.objects.create_user(
            username="tech", password="pw", first_name="Salma", last_name="Benali"
        )
        self.op_tech = Operateur.objects.create(
            user=self.user_tech, role=Operateur.Role.TECH, telephone="0600000001"
        )
        self.user_mgr = User.objects.create_user(
            username="mgr", password="pw", first_name="Karim", last_name="Idrissi"
        )
        self.op_mgr = Operateur.objects.create(
            user=self.user_mgr, role=Operateur.Role.MANAGER, telephone="0600000002"
        )
        self.user_plain = User.objects.create_user(username="plain", password="pw")

        debut = timezone.now() - timedelta(hours=2)
        fin = timezone.now() - timedelta(hours=1)
        self.incident_closed = Incident.objects.create(
            debut=debut,
            fin=fin,
            duree=fin - debut,
            en_cours=False,
            temperature_min=1.2,
            temperature_max=11.8,
            ack1=True,
            message1="Intervention réussie : porte refermée et vérification effectuée.",
            ack2=False,
            message2="",
        )
        self.incident_open = Incident.objects.create(
            debut=timezone.now() - timedelta(minutes=15),
            en_cours=True,
            temperature_min=0.5,
            temperature_max=9.7,
        )

    def test_incidents_page_shows_only_essential_columns_and_links(self):
        self.client.force_login(self.user_tech)
        resp = self.client.get(reverse("incidents"))
        self.assertEqual(resp.status_code, 200)
        archive_url = reverse("archivage", args=[self.incident_closed.pk])
        self.assertContains(resp, f'href="{archive_url}"')
        self.assertContains(resp, f"#{self.incident_closed.id}")
        self.assertNotContains(resp, "Intervention réussie")
        self.assertNotContains(resp, "11.8")
        self.assertNotContains(resp, "1.2 °C")
        self.assertNotContains(resp, "Temp max")
        self.assertNotContains(resp, "Temp min")
        self.assertNotContains(resp, "ack-form")

    def test_archivage_page_displays_all_incident_details(self):
        self.client.force_login(self.user_tech)
        resp = self.client.get(reverse("archivage", args=[self.incident_closed.pk]))
        self.assertEqual(resp.status_code, 200)
        self.assertTemplateUsed(resp, "archivage.html")
        self.assertContains(resp, f"#{self.incident_closed.id}")
        self.assertContains(resp, "1.2 °C")
        self.assertContains(resp, "11.8 °C")
        self.assertContains(resp, "Salma Benali")
        self.assertContains(resp, "Intervention réussie : porte refermée et vérification effectuée.")
        self.assertContains(resp, "Karim Idrissi")
        self.assertContains(resp, reverse("incident_pdf", args=[self.incident_closed.pk]))

    def test_archivage_open_incident_without_ack(self):
        self.client.force_login(self.user_tech)
        resp = self.client.get(reverse("archivage", args=[self.incident_open.pk]))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Non clôturé")
        self.assertContains(resp, "Aucun opérateur n'a encore acquitté cet incident.")
        self.assertContains(resp, 'name="next" value="archivage"')

    def test_archivage_closed_incident_hides_ack_form(self):
        self.client.force_login(self.user_mgr)
        resp = self.client.get(reverse("archivage", args=[self.incident_closed.pk]))
        self.assertEqual(resp.status_code, 200)
        self.assertNotContains(resp, '<form class="ack-form"')
        self.assertNotContains(resp, 'name="next" value="archivage"')
        self.assertNotContains(resp, "Valider l'acquittement")

    def test_ack_closed_incident_is_forbidden(self):
        self.client.force_login(self.user_mgr)
        resp = self.client.post(
            reverse("ack", args=[self.incident_closed.pk]),
            {"message": "Tentative tardive", "next": "archivage"},
        )
        self.assertEqual(resp.status_code, 403)
        self.incident_closed.refresh_from_db()
        self.assertFalse(self.incident_closed.ack2)
        self.assertEqual(self.incident_closed.message2, "")

    def test_ack_from_archivage_redirects_back_to_archivage(self):
        self.client.force_login(self.user_mgr)
        resp = self.client.post(
            reverse("ack", args=[self.incident_open.pk]),
            {"message": "Pris en charge par manager", "next": "archivage"},
        )
        self.assertRedirects(resp, reverse("archivage", args=[self.incident_open.pk]))
        self.incident_open.refresh_from_db()
        self.assertTrue(self.incident_open.ack2)
        self.assertEqual(self.incident_open.message2, "Pris en charge par manager")

    def test_incident_pdf_export_is_valid_pdf_with_expected_content(self):
        self.client.force_login(self.user_tech)
        resp = self.client.get(reverse("incident_pdf", args=[self.incident_closed.pk]))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp["Content-Type"], "application/pdf")
        self.assertIn(
            f'filename="incident_{self.incident_closed.id}.pdf"',
            resp["Content-Disposition"],
        )
        pdf = resp.content
        self.assertTrue(pdf.startswith(b"%PDF-1.4\n"))
        self.assertTrue(pdf.rstrip().endswith(b"%%EOF"))
        # Vérifier la présence des champs clés encodés en WinAnsi (cp1252)
        self.assertIn(f"Incident #{self.incident_closed.id}".encode("cp1252"), pdf)
        self.assertIn("1.2 °C".encode("cp1252"), pdf)
        self.assertIn("11.8 °C".encode("cp1252"), pdf)
        self.assertIn("Salma Benali".encode("cp1252"), pdf)
        self.assertIn("Intervention réussie".encode("cp1252"), pdf)
        # Vérifier que la table xref pointe bien vers des objets réels
        xref_pos = int(pdf.split(b"startxref\n")[1].split(b"\n")[0])
        self.assertTrue(pdf[xref_pos:].startswith(b"xref\n"))

    def test_incident_pdf_multipage_with_long_message(self):
        self.incident_closed.ack2 = True
        self.incident_closed.message2 = " ".join(["Vérification complète de la chambre froide."] * 180)
        self.incident_closed.ack3 = True
        self.incident_closed.message3 = " ".join(["Rapport CEO validé et archivé."] * 180)
        self.incident_closed.save()

        self.client.force_login(self.user_tech)
        resp = self.client.get(reverse("incident_pdf", args=[self.incident_closed.pk]))
        self.assertEqual(resp.status_code, 200)
        pdf = resp.content
        import re
        self.assertTrue(pdf.startswith(b"%PDF-1.4\n"))
        self.assertTrue(pdf.rstrip().endswith(b"%%EOF"))
        m = re.search(rb"/Count (\d+)", pdf)
        self.assertIsNotNone(m)
        self.assertGreaterEqual(int(m.group(1)), 2)
        xref_pos = int(pdf.split(b"startxref\n")[1].split(b"\n")[0])
        self.assertTrue(pdf[xref_pos:].startswith(b"xref\n"))
        self.assertIn(rb"\(suite\)", pdf)

    def test_access_requires_login_and_operator_profile(self):
        archive_url = reverse("archivage", args=[self.incident_closed.pk])
        pdf_url = reverse("incident_pdf", args=[self.incident_closed.pk])

        self.assertEqual(self.client.get(archive_url).status_code, 302)
        self.assertEqual(self.client.get(pdf_url).status_code, 302)

        self.client.force_login(self.user_plain)
        self.assertEqual(self.client.get(archive_url).status_code, 403)
        self.assertEqual(self.client.get(pdf_url).status_code, 403)


class EscaladeAlertesTests(TestCase):
    def setUp(self):
        cache.clear()
        Seuils(low_limit=2, high_limit=8).save()

        self.user_tech = User.objects.create_user(
            username="tech1",
            password="pw",
            email="tech1@example.com",
            first_name="Salma",
            last_name="Benali",
        )
        self.op_tech = Operateur.objects.create(
            user=self.user_tech,
            role=Operateur.Role.TECH,
            telephone="0600000001",
            token_telegram="TECH-TOKEN-NOT-USED",
            chat_id_telegram="111111",
        )

        self.user_mgr = User.objects.create_user(
            username="mgr1",
            password="pw",
            email="mgr1@example.com",
            first_name="Karim",
            last_name="Idrissi",
        )
        self.op_mgr = Operateur.objects.create(
            user=self.user_mgr,
            role=Operateur.Role.MANAGER,
            telephone="0600000002",
            token_telegram="MGR-TOKEN-NOT-USED",
            chat_id_telegram="222222",
        )

        self.user_ceo = User.objects.create_user(
            username="ceo1",
            password="pw",
            email="ceo1@example.com",
            first_name="Nadia",
            last_name="Amrani",
        )
        self.op_ceo = Operateur.objects.create(
            user=self.user_ceo,
            role=Operateur.Role.CEO,
            telephone="0600000003",
            token_telegram="FAKE-CEO-BOT-TOKEN",
            chat_id_telegram="333333",
        )

    def _creer_mesure(self, temp, hum=55.0):
        return Dht11.objects.create(temp=temp, hum=hum)

    def test_get_destinataire_selon_compteur(self):
        self.assertIsNone(get_destinataire_selon_compteur(0))
        self.assertEqual(get_destinataire_selon_compteur(1), Operateur.Role.TECH)
        self.assertEqual(get_destinataire_selon_compteur(3), Operateur.Role.TECH)
        self.assertEqual(get_destinataire_selon_compteur(4), Operateur.Role.MANAGER)
        self.assertEqual(get_destinataire_selon_compteur(6), Operateur.Role.MANAGER)
        self.assertEqual(get_destinataire_selon_compteur(7), Operateur.Role.CEO)
        self.assertEqual(get_destinataire_selon_compteur(15), Operateur.Role.CEO)

    @patch("DHT.services.envoyer_push")
    @patch("DHT.services.envoyer_telegram")
    @patch("DHT.services.envoyer_email")
    def test_compteur_1_alerte_technical_fridge_manager_avec_token_ceo(
        self, mock_email, mock_telegram, mock_push
    ):
        traiter_mesure(self._creer_mesure(12.5))

        incident = Incident.objects.get(en_cours=True)
        self.assertEqual(incident.compteur, 1)
        self.assertEqual(incident.dernier_palier_alerte, Operateur.Role.TECH)

        mock_email.assert_called_once()
        self.assertEqual(mock_email.call_args.args[0], self.user_tech)
        self.assertIn("Accuser réception", mock_email.call_args.args[1])

        mock_telegram.assert_called_once()
        self.assertEqual(mock_telegram.call_args.args[0], self.user_tech)
        self.assertEqual(mock_telegram.call_args.kwargs["token"], "FAKE-CEO-BOT-TOKEN")

        mock_push.assert_called_once()
        self.assertEqual(mock_push.call_args.args[0], self.user_tech)
        self.assertIn(
            reverse("archivage", args=[incident.pk]),
            mock_push.call_args.kwargs["url"],
        )

    @patch("DHT.services.envoyer_push")
    @patch("DHT.services.envoyer_telegram")
    @patch("DHT.services.envoyer_email")
    def test_escalade_compteur_4_manager_et_compteur_7_ceo_sans_doublons(
        self, mock_email, mock_telegram, mock_push
    ):
        # Mesures 1, 2, 3 : palier TECH (une seule alerte au compteur 1)
        for _ in range(3):
            traiter_mesure(self._creer_mesure(11.0))

        incident = Incident.objects.get(en_cours=True)
        self.assertEqual(incident.compteur, 3)
        self.assertEqual(mock_email.call_count, 1)
        self.assertEqual(mock_telegram.call_count, 1)
        self.assertEqual(mock_push.call_count, 1)

        # Mesure 4 : passage au palier MANAGER (alerte déclenchée)
        traiter_mesure(self._creer_mesure(12.0))
        incident.refresh_from_db()
        self.assertEqual(incident.compteur, 4)
        self.assertEqual(incident.dernier_palier_alerte, Operateur.Role.MANAGER)
        self.assertEqual(mock_email.call_count, 2)
        self.assertEqual(mock_email.call_args.args[0], self.user_mgr)
        self.assertEqual(mock_telegram.call_args.args[0], self.user_mgr)
        self.assertEqual(mock_push.call_args.args[0], self.user_mgr)
        self.assertEqual(mock_telegram.call_args.kwargs["token"], "FAKE-CEO-BOT-TOKEN")

        # Mesures 5 et 6 : toujours palier MANAGER (pas de doublon)
        traiter_mesure(self._creer_mesure(12.5))
        traiter_mesure(self._creer_mesure(13.0))
        incident.refresh_from_db()
        self.assertEqual(incident.compteur, 6)
        self.assertEqual(mock_email.call_count, 2)
        self.assertEqual(mock_telegram.call_count, 2)
        self.assertEqual(mock_push.call_count, 2)

        # Mesure 7 : passage au palier CEO (alerte déclenchée)
        traiter_mesure(self._creer_mesure(14.0))
        incident.refresh_from_db()
        self.assertEqual(incident.compteur, 7)
        self.assertEqual(incident.dernier_palier_alerte, Operateur.Role.CEO)
        self.assertEqual(mock_email.call_count, 3)
        self.assertEqual(mock_email.call_args.args[0], self.user_ceo)
        self.assertEqual(mock_telegram.call_args.args[0], self.user_ceo)
        self.assertEqual(mock_push.call_args.args[0], self.user_ceo)
        self.assertEqual(mock_telegram.call_args.kwargs["token"], "FAKE-CEO-BOT-TOKEN")

        # Mesure 8 : toujours palier CEO (pas de doublon)
        traiter_mesure(self._creer_mesure(15.0))
        incident.refresh_from_db()
        self.assertEqual(incident.compteur, 8)
        self.assertEqual(mock_email.call_count, 3)
        self.assertEqual(mock_telegram.call_count, 3)
        self.assertEqual(mock_push.call_count, 3)

    def test_plusieurs_utilisateurs_meme_role_interdit(self):
        user_tech2 = User.objects.create_user(
            username="tech2",
            password="pw",
            email="tech2@example.com",
        )
        with self.assertRaises(IntegrityError):
            Operateur.objects.create(
                user=user_tech2,
                role=Operateur.Role.TECH,
                telephone="0600000011",
                chat_id_telegram="111222",
            )

    @patch("DHT.services.envoyer_telegram")
    @patch("DHT.services.envoyer_email")
    def test_remise_a_zero_compteur_fin_incident(self, mock_email, mock_telegram):
        traiter_mesure(self._creer_mesure(12.0))
        traiter_mesure(self._creer_mesure(13.0))
        incident = Incident.objects.get(en_cours=True)
        self.assertEqual(incident.compteur, 2)

        # Retour dans les seuils [2, 8]
        traiter_mesure(self._creer_mesure(5.0))
        incident.refresh_from_db()
        self.assertFalse(incident.en_cours)
        self.assertEqual(incident.compteur, 0)
        self.assertIsNotNone(incident.fin)

        # Un nouvel incident doit recommencer à compteur = 1 et notifier TECH
        traiter_mesure(self._creer_mesure(1.0))
        nouvel_incident = Incident.objects.get(en_cours=True)
        self.assertNotEqual(nouvel_incident.pk, incident.pk)
        self.assertEqual(nouvel_incident.compteur, 1)
        self.assertEqual(mock_email.call_count, 2)
        self.assertEqual(mock_telegram.call_count, 2)

    @patch("DHT.services.telebot")
    @patch("DHT.services.send_mail")
    def test_echec_envoi_email_et_telegram_sans_plantage(
        self, mock_send_mail, mock_telebot
    ):
        mock_send_mail.side_effect = RuntimeError("SMTP indisponible")
        mock_bot = MagicMock()
        mock_bot.send_message.side_effect = RuntimeError("Telegram injoignable")
        mock_telebot.TeleBot.return_value = mock_bot

        with self.assertLogs("DHT.services", level="ERROR") as logs:
            traiter_mesure(self._creer_mesure(14.0))

        # Le traitement ne plante pas et l'incident est correctement enregistré
        incident = Incident.objects.get(en_cours=True)
        self.assertEqual(incident.compteur, 1)
        self.assertEqual(incident.dernier_palier_alerte, Operateur.Role.TECH)
        self.assertTrue(mock_send_mail.called)
        # Vérifier que TeleBot a été instancié avec le token du CEO (et non celui du TECH)
        mock_telebot.TeleBot.assert_called_once_with("FAKE-CEO-BOT-TOKEN", threaded=False)
        self.assertTrue(mock_bot.send_message.called)
        # Vérifier que les deux échecs ont bien été loggués
        joined_logs = "\n".join(logs.output)
        self.assertIn("Échec d'envoi de l'e-mail", joined_logs)
        self.assertIn("Échec d'envoi Telegram", joined_logs)
        # Le token ne doit jamais apparaître dans les logs d'erreur
        self.assertNotIn("FAKE-CEO-BOT-TOKEN", joined_logs)

    @override_settings(TELEGRAM_TOKEN="SETTINGS-FALLBACK-TOKEN")
    def test_get_ceo_telegram_token_fallback_env(self):
        self.op_ceo.token_telegram = ""
        self.op_ceo.save(update_fields=["token_telegram"])
        with patch.dict("os.environ", {"TELEGRAM_BOT_TOKEN": "ENV-CEO-TOKEN"}):
            self.assertEqual(get_ceo_telegram_token(), "ENV-CEO-TOKEN")
        with patch.dict("os.environ", {}, clear=True):
            self.assertEqual(get_ceo_telegram_token(), "SETTINGS-FALLBACK-TOKEN")

    def test_accuse_reception_par_lien_email(self):
        incident = Incident.objects.create(
            debut=timezone.now() - timedelta(minutes=5),
            en_cours=True,
            temperature_min=1.0,
            temperature_max=10.5,
            compteur=1,
        )
        url = reverse(
            "ack_by_token",
            args=[generer_token_acquittement(incident, self.user_tech, Operateur.Role.TECH)],
        )

        # GET affiche le formulaire sans acquitter automatiquement (anti-scanner mail)
        resp_get = self.client.get(url)
        self.assertEqual(resp_get.status_code, 200)
        incident.refresh_from_db()
        self.assertFalse(incident.ack1)

        # POST enregistre l'accusé de réception
        resp_post = self.client.post(url, {"message": "Intervention depuis e-mail"})
        self.assertEqual(resp_post.status_code, 200)
        incident.refresh_from_db()
        self.assertTrue(incident.ack1)
        self.assertEqual(incident.message1, "Intervention depuis e-mail")

        # Token invalide rejeté
        resp_bad = self.client.get(reverse("ack_by_token", args=["token-invalide"]))
        self.assertEqual(resp_bad.status_code, 400)

    @patch("DHT.views.repondre_callback_telegram")
    def test_accuse_reception_par_telegram_webhook(self, mock_reply):
        incident = Incident.objects.create(
            debut=timezone.now() - timedelta(minutes=5),
            en_cours=True,
            temperature_min=1.0,
            temperature_max=11.0,
            compteur=1,
        )
        webhook_url = reverse("telegram_webhook")

        # Chat ID inconnu -> 403
        bad_update = {
            "callback_query": {
                "id": "cb-1",
                "from": {"id": 999999},
                "data": f"ack:{incident.pk}:TECH",
            }
        }
        resp_forbidden = self.client.post(
            webhook_url,
            data=json.dumps(bad_update),
            content_type="application/json",
        )
        self.assertEqual(resp_forbidden.status_code, 403)
        incident.refresh_from_db()
        self.assertFalse(incident.ack1)

        # Chat ID du TECH -> acquittement enregistré
        ok_update = {
            "callback_query": {
                "id": "cb-2",
                "from": {"id": int(self.op_tech.chat_id_telegram)},
                "data": f"ack:{incident.pk}:TECH",
            }
        }
        resp_ok = self.client.post(
            webhook_url,
            data=json.dumps(ok_update),
            content_type="application/json",
        )
        self.assertEqual(resp_ok.status_code, 200)
        incident.refresh_from_db()
        self.assertTrue(incident.ack1)
        self.assertIn("Telegram", incident.message1)
        self.assertTrue(mock_reply.called)

    @patch("DHT.services.telebot")
    def test_envoyer_telegram_succes_et_format_payload(self, mock_telebot):
        mock_bot = MagicMock()
        mock_telebot.TeleBot.return_value = mock_bot

        ok = envoyer_telegram(self.user_tech, "Test alerte")
        self.assertTrue(ok)
        mock_telebot.TeleBot.assert_called_once_with("FAKE-CEO-BOT-TOKEN", threaded=False)
        mock_bot.send_message.assert_called_once_with(
            self.op_tech.chat_id_telegram,
            "Test alerte",
        )

    @patch("DHT.services.send_mail")
    def test_envoyer_email_avec_bouton_html(self, mock_send_mail):
        ok = envoyer_email(
            self.user_tech,
            "Message texte",
            subject="Sujet test",
            ack_url="https://example.test/incidents/ack/abc/",
        )
        self.assertTrue(ok)
        kwargs = mock_send_mail.call_args.kwargs
        self.assertEqual(kwargs["recipient_list"], ["tech1@example.com"])
        self.assertIn("https://example.test/incidents/ack/abc/", kwargs["html_message"])


@override_settings(
    VAPID_PUBLIC_KEY="FAKE-PUBLIC-KEY",
    VAPID_PRIVATE_KEY="FAKE-PRIVATE-KEY",
    VAPID_ADMIN_EMAIL="admin@example.com",
)
class WebPushNotificationsTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="push_tech",
            password="pw",
            first_name="Salma",
            last_name="Benali",
        )
        self.op = Operateur.objects.create(
            user=self.user,
            role=Operateur.Role.TECH,
            telephone="0600000099",
        )
        self.sub_payload = {
            "endpoint": "https://push.example.test/sub/123",
            "keys": {
                "p256dh": "FAKE-P256DH",
                "auth": "FAKE-AUTH",
            },
        }

    @patch("DHT.services.webpush")
    def test_abonnement_valide_recoit_un_envoi(self, mock_webpush):
        sub = PushSubscription.objects.create(
            user=self.user,
            endpoint=self.sub_payload["endpoint"],
            p256dh="FAKE-P256DH",
            auth="FAKE-AUTH",
        )

        sent = envoyer_push(
            self.user,
            title="Alerte #1",
            body="Température trop haute",
            url="https://app.example.test/incidents/1/archivage/",
            ack_url="https://app.example.test/incidents/ack/token/",
        )

        self.assertEqual(sent, 1)
        mock_webpush.assert_called_once()
        kwargs = mock_webpush.call_args.kwargs
        self.assertEqual(kwargs["subscription_info"]["endpoint"], sub.endpoint)
        self.assertEqual(kwargs["subscription_info"]["keys"]["p256dh"], "FAKE-P256DH")
        self.assertEqual(kwargs["subscription_info"]["keys"]["auth"], "FAKE-AUTH")
        self.assertEqual(kwargs["vapid_private_key"], "FAKE-PRIVATE-KEY")
        self.assertEqual(kwargs["vapid_claims"], {"sub": "mailto:admin@example.com"})
        data = json.loads(kwargs["data"])
        self.assertEqual(data["title"], "Alerte #1")
        self.assertEqual(data["body"], "Température trop haute")
        self.assertEqual(data["url"], "https://app.example.test/incidents/1/archivage/")
        self.assertEqual(data["ack_url"], "https://app.example.test/incidents/ack/token/")

    @patch("DHT.services.webpush")
    def test_410_supprime_abonnement(self, mock_webpush):
        sub = PushSubscription.objects.create(
            user=self.user,
            endpoint=self.sub_payload["endpoint"],
            p256dh="FAKE-P256DH",
            auth="FAKE-AUTH",
        )
        fake_resp = MagicMock()
        fake_resp.status_code = 410
        exc = RuntimeError("Subscription expired")
        exc.response = fake_resp
        mock_webpush.side_effect = exc

        with self.assertLogs("DHT.services", level="INFO") as logs:
            sent = envoyer_push(self.user, "Alerte", "Corps", "/incidents/1/archivage/")

        self.assertEqual(sent, 0)
        self.assertFalse(PushSubscription.objects.filter(pk=sub.pk).exists())
        self.assertIn("410", "\n".join(logs.output))

    @patch("DHT.services.webpush")
    def test_404_supprime_abonnement(self, mock_webpush):
        sub = PushSubscription.objects.create(
            user=self.user,
            endpoint="https://push.example.test/sub/404",
            p256dh="FAKE-P256DH",
            auth="FAKE-AUTH",
        )
        fake_resp = MagicMock()
        fake_resp.status_code = 404
        exc = RuntimeError("Not found")
        exc.response = fake_resp
        mock_webpush.side_effect = exc

        sent = envoyer_push(self.user, "Alerte", "Corps", "/incidents/1/archivage/")

        self.assertEqual(sent, 0)
        self.assertFalse(PushSubscription.objects.filter(pk=sub.pk).exists())

    @patch("DHT.services.webpush")
    def test_erreur_reseau_est_loggee_sans_exception(self, mock_webpush):
        sub = PushSubscription.objects.create(
            user=self.user,
            endpoint=self.sub_payload["endpoint"],
            p256dh="FAKE-P256DH",
            auth="FAKE-AUTH",
        )
        mock_webpush.side_effect = ConnectionError("Réseau indisponible")

        with self.assertLogs("DHT.services", level="ERROR") as logs:
            sent = envoyer_push(self.user, "Alerte", "Corps", "/incidents/1/archivage/")

        self.assertEqual(sent, 0)
        # L'abonnement est conservé lors d'une erreur réseau transitoire
        self.assertTrue(PushSubscription.objects.filter(pk=sub.pk).exists())
        joined = "\n".join(logs.output)
        self.assertIn("Échec d'envoi Web Push", joined)
        self.assertNotIn("FAKE-PRIVATE-KEY", joined)
        self.assertNotIn("FAKE-AUTH", joined)

    def test_subscribe_exige_connexion(self):
        resp = self.client.post(
            reverse("push_subscribe"),
            data=json.dumps(self.sub_payload),
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 302)
        self.assertIn(reverse("login"), resp.url)
        self.assertEqual(PushSubscription.objects.count(), 0)

    def test_subscribe_et_unsubscribe_utilisateur_connecte(self):
        self.client.force_login(self.user)

        resp_create = self.client.post(
            reverse("push_subscribe"),
            data=json.dumps(self.sub_payload),
            content_type="application/json",
        )
        self.assertEqual(resp_create.status_code, 201)
        self.assertEqual(PushSubscription.objects.count(), 1)

        # Mise à jour idempotente du même endpoint
        updated = {
            "endpoint": self.sub_payload["endpoint"],
            "keys": {"p256dh": "NEW-P256DH", "auth": "NEW-AUTH"},
        }
        resp_update = self.client.post(
            reverse("push_subscribe"),
            data=json.dumps(updated),
            content_type="application/json",
        )
        self.assertEqual(resp_update.status_code, 200)
        self.assertEqual(PushSubscription.objects.count(), 1)
        sub = PushSubscription.objects.get()
        self.assertEqual(sub.p256dh, "NEW-P256DH")

        # Désabonnement
        resp_unsub = self.client.post(
            reverse("push_unsubscribe"),
            data=json.dumps({"endpoint": self.sub_payload["endpoint"]}),
            content_type="application/json",
        )
        self.assertEqual(resp_unsub.status_code, 200)
        self.assertEqual(PushSubscription.objects.count(), 0)

    def test_service_worker_servi_a_la_racine(self):
        resp = self.client.get(reverse("service_worker"))
        self.assertEqual(resp.status_code, 200)
        self.assertIn("javascript", resp["Content-Type"])
        self.assertEqual(resp["Service-Worker-Allowed"], "/")

    def test_acquittement_depuis_page_alerte_enregistre_utilisateur_et_heure(self):
        incident = Incident.objects.create(
            debut=timezone.now() - timedelta(minutes=10),
            en_cours=True,
            temperature_min=1.0,
            temperature_max=11.0,
            compteur=1,
        )
        self.client.force_login(self.user)
        resp = self.client.post(
            reverse("ack", args=[incident.pk]),
            {"message": "Vu depuis notification Web Push", "next": "archivage"},
        )
        self.assertRedirects(resp, reverse("archivage", args=[incident.pk]))
        incident.refresh_from_db()
        self.assertTrue(incident.ack1)
        self.assertEqual(incident.ack1_by, self.user)
        self.assertIsNotNone(incident.ack1_at)
