from datetime import timedelta
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import Incident, Operateur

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
