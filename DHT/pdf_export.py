"""Générateur PDF minimal (PDF 1.4, sans dépendance externe) pour les rapports d'incidents."""

from django.utils import timezone

PAGE_WIDTH = 595.28   # A4 width in points
PAGE_HEIGHT = 841.89  # A4 height in points
MARGIN_X = 44.0
CONTENT_WIDTH = PAGE_WIDTH - 2 * MARGIN_X

# Approximation conservative de la largeur moyenne d'un caractère Helvetica (en fraction de font_size)
_CHAR_WIDTH_FACTORS = {
    " ": 0.28, "!": 0.28, '"': 0.35, "#": 0.56, "$": 0.56, "%": 0.89, "&": 0.67,
    "'": 0.19, "(": 0.33, ")": 0.33, "*": 0.39, "+": 0.58, ",": 0.28, "-": 0.33,
    ".": 0.28, "/": 0.28, ":": 0.28, ";": 0.28, "<": 0.58, "=": 0.58, ">": 0.58,
    "?": 0.56, "@": 1.02, "[": 0.28, "\\": 0.28, "]": 0.28, "_": 0.56, "|": 0.26,
    "i": 0.22, "j": 0.22, "l": 0.22, "f": 0.28, "t": 0.28, "r": 0.33, "I": 0.28,
    "m": 0.83, "w": 0.72, "M": 0.83, "W": 0.94, "°": 0.40, "—": 1.0, "•": 0.35,
}


def _estimate_text_width(text, font_size, bold=False):
    total = 0.0
    for ch in text:
        if ch in _CHAR_WIDTH_FACTORS:
            factor = _CHAR_WIDTH_FACTORS[ch]
        elif ch.isupper():
            factor = 0.67
        elif ch.isdigit():
            factor = 0.56
        else:
            factor = 0.52
        total += factor
    if bold:
        total *= 1.06
    return total * font_size


def _pdf_escape(text):
    """Encode une chaîne en WinAnsi (cp1252) et échappe les caractères spéciaux PDF."""
    safe = (text or "").replace("\r\n", " ").replace("\n", " ").replace("\r", " ")
    raw = safe.encode("cp1252", errors="replace")
    out = bytearray()
    for b in raw:
        if b in (ord("\\"), ord("("), ord(")")):
            out.append(ord("\\"))
            out.append(b)
        elif b < 32:
            out.append(ord(" "))
        else:
            out.append(b)
    return out.decode("latin-1")


def _wrap_text(text, max_width, font_size, bold=False):
    """Découpe un texte multi-lignes selon une largeur maximale en points."""
    lines = []
    paragraphs = (text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    for para in paragraphs:
        stripped = para.strip()
        if not stripped:
            lines.append("")
            continue
        words = stripped.split()
        current = ""
        for word in words:
            candidate = word if not current else f"{current} {word}"
            if _estimate_text_width(candidate, font_size, bold=bold) <= max_width:
                current = candidate
                continue
            if current:
                lines.append(current)
                current = ""
            # Si un mot seul est plus large que la ligne, on le coupe
            if _estimate_text_width(word, font_size, bold=bold) <= max_width:
                current = word
            else:
                chunk = ""
                for ch in word:
                    if chunk and _estimate_text_width(chunk + ch, font_size, bold=bold) > max_width:
                        lines.append(chunk)
                        chunk = ch
                    else:
                        chunk += ch
                current = chunk
        if current:
            lines.append(current)
    return lines or [""]


class _PdfCanvas:
    """Canvas PDF multi-pages simple."""

    def __init__(self):
        self.pages = []
        self._commands = []
        self.new_page()

    def new_page(self):
        self._commands = []
        self.pages.append(self._commands)

    def _rgb(self, color):
        r, g, b = color
        return f"{r:.3f} {g:.3f} {b:.3f}"

    def fill_rect(self, x, y, w, h, color):
        self._commands.append(f"{self._rgb(color)} rg {x:.2f} {y:.2f} {w:.2f} {h:.2f} re f")

    def stroke_rect(self, x, y, w, h, color, line_width=0.75):
        self._commands.append(
            f"{self._rgb(color)} RG {line_width:.2f} w {x:.2f} {y:.2f} {w:.2f} {h:.2f} re S"
        )

    def fill_and_stroke_rect(self, x, y, w, h, fill_color, stroke_color, line_width=0.75):
        self._commands.append(
            f"{self._rgb(fill_color)} rg {self._rgb(stroke_color)} RG "
            f"{line_width:.2f} w {x:.2f} {y:.2f} {w:.2f} {h:.2f} re B"
        )

    def line(self, x1, y1, x2, y2, color, line_width=0.75):
        self._commands.append(
            f"{self._rgb(color)} RG {line_width:.2f} w "
            f"{x1:.2f} {y1:.2f} m {x2:.2f} {y2:.2f} l S"
        )

    def text(self, x, y, content, size=10, bold=False, color=(0.07, 0.09, 0.15), align="left"):
        font = "/F2" if bold else "/F1"
        tx = x
        if align in ("center", "right"):
            tw = _estimate_text_width(content, size, bold=bold)
            if align == "center":
                tx = x - tw / 2.0
            else:
                tx = x - tw
        escaped = _pdf_escape(content)
        self._commands.append(
            f"BT {font} {size:.2f} Tf {self._rgb(color)} rg "
            f"1 0 0 1 {tx:.2f} {y:.2f} Tm ({escaped}) Tj ET"
        )

    def build(self):
        # Ajouter le pied de page sur chaque page
        total_pages = len(self.pages)
        generated = timezone.localtime(timezone.now()).strftime("%d/%m/%Y %H:%M")
        for idx, cmds in enumerate(self.pages, start=1):
            self._commands = cmds
            self.line(MARGIN_X, 40, PAGE_WIDTH - MARGIN_X, 40, (0.85, 0.87, 0.90), 0.6)
            self.text(
                MARGIN_X, 26,
                f"Cold Chain Monitoring — Exporté le {generated}",
                size=8, color=(0.42, 0.45, 0.50),
            )
            self.text(
                PAGE_WIDTH - MARGIN_X, 26,
                f"Page {idx} / {total_pages}",
                size=8, color=(0.42, 0.45, 0.50), align="right",
            )

        objects = []

        def add_obj(body_bytes):
            objects.append(body_bytes)
            return len(objects)

        # Réserver 1: Catalog, 2: Pages
        catalog_id = add_obj(b"")
        pages_id = add_obj(b"")

        # Polices Type1 standard avec WinAnsiEncoding pour les accents français
        font_regular_id = add_obj(
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"
        )
        font_bold_id = add_obj(
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>"
        )

        page_ids = []
        for cmds in self.pages:
            stream_data = "\n".join(cmds).encode("latin-1")
            content_obj = (
                f"<< /Length {len(stream_data)} >>\nstream\n".encode("ascii")
                + stream_data
                + b"\nendstream"
            )
            content_id = add_obj(content_obj)
            page_obj = (
                f"<< /Type /Page /Parent {pages_id} 0 R "
                f"/MediaBox [0 0 {PAGE_WIDTH:.2f} {PAGE_HEIGHT:.2f}] "
                f"/Resources << /Font << /F1 {font_regular_id} 0 R /F2 {font_bold_id} 0 R >> >> "
                f"/Contents {content_id} 0 R >>"
            ).encode("ascii")
            page_ids.append(add_obj(page_obj))

        kids = " ".join(f"{pid} 0 R" for pid in page_ids)
        objects[catalog_id - 1] = f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode("ascii")
        objects[pages_id - 1] = (
            f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>"
        ).encode("ascii")

        buf = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        offsets = [0]
        for idx, obj in enumerate(objects, start=1):
            offsets.append(len(buf))
            buf.extend(f"{idx} 0 obj\n".encode("ascii"))
            buf.extend(obj)
            buf.extend(b"\nendobj\n")

        xref_offset = len(buf)
        buf.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
        buf.extend(b"0000000000 65535 f \n")
        for off in offsets[1:]:
            buf.extend(f"{off:010d} 00000 n \n".encode("ascii"))

        buf.extend(
            f"trailer\n<< /Size {len(objects) + 1} /Root {catalog_id} 0 R >>\n"
            f"startxref\n{xref_offset}\n%%EOF\n".encode("ascii")
        )
        return bytes(buf)


def generate_incident_pdf(context):
    """Construit et retourne les octets PDF du rapport d'archivage d'un incident."""
    incident = context["incident"]
    debut_str = context["debut_str"]
    fin_str = context["fin_str"] or "Non clôturé"
    duree_str = context["duree_str"]
    operateurs_acquittes = context["operateurs_acquittes"]
    operateurs_en_attente = context["operateurs_en_attente"]

    # Palette claire adaptée à l'impression
    c_brand = (0.145, 0.388, 0.922)       # #2563eb
    c_ink = (0.067, 0.094, 0.153)         # #111827
    c_secondary = (0.216, 0.255, 0.318)   # #374151
    c_muted = (0.420, 0.447, 0.502)       # #6b7280
    c_surface = (0.976, 0.980, 0.984)     # #f9fafb
    c_border = (0.820, 0.835, 0.859)      # #d1d5db
    c_danger = (0.863, 0.149, 0.149)      # #dc2626
    c_danger_bg = (0.996, 0.949, 0.949)   # #fef2f2
    c_success = (0.086, 0.639, 0.290)     # #16a34a
    c_success_bg = (0.941, 0.992, 0.957)  # #f0fdf4
    c_white = (1.0, 1.0, 1.0)
    c_temp_min_bg = (0.937, 0.965, 1.0)   # #eff6ff
    c_temp_min_fg = (0.114, 0.306, 0.847) # #1d4ed8
    c_temp_max_bg = (1.0, 0.957, 0.929)   # #fff4ed
    c_temp_max_fg = (0.761, 0.255, 0.047) # #c2410c

    canvas = _PdfCanvas()

    # Bandeau d'en-tête
    header_h = 84.0
    canvas.fill_rect(0, PAGE_HEIGHT - header_h, PAGE_WIDTH, header_h, c_brand)
    canvas.text(MARGIN_X, PAGE_HEIGHT - 34, "COLD CHAIN MONITORING", size=9.5, bold=True, color=(0.86, 0.92, 1.0))
    canvas.text(MARGIN_X, PAGE_HEIGHT - 60, f"Fiche d'archivage — Incident #{incident.id}", size=20, bold=True, color=c_white)

    # Badge état dans l'en-tête
    status_label = "EN COURS" if incident.en_cours else "CLÔTURÉ"
    status_bg = c_danger if incident.en_cours else c_success
    badge_w = 88.0
    badge_h = 24.0
    badge_x = PAGE_WIDTH - MARGIN_X - badge_w
    badge_y = PAGE_HEIGHT - 56
    canvas.fill_rect(badge_x, badge_y, badge_w, badge_h, status_bg)
    canvas.text(badge_x + badge_w / 2.0, badge_y + 8, status_label, size=9, bold=True, color=c_white, align="center")

    y = PAGE_HEIGHT - header_h - 30.0

    # Section 1 : Informations générales
    canvas.text(MARGIN_X, y, "INFORMATIONS GÉNÉRALES", size=10, bold=True, color=c_brand)
    y -= 8
    canvas.line(MARGIN_X, y, PAGE_WIDTH - MARGIN_X, y, c_border, 0.8)
    y -= 14

    info_rows = [
        ("Numéro de l'incident", f"#{incident.id}", "État", "En cours" if incident.en_cours else "Clôturé"),
        ("Date de début", debut_str, "Date de fin", fin_str),
        ("Durée", duree_str, "Acquittements", f"{len(operateurs_acquittes)} / 3"),
    ]
    row_h = 44.0
    col_w = (CONTENT_WIDTH - 12.0) / 2.0
    for left_label, left_val, right_label, right_val in info_rows:
        canvas.fill_and_stroke_rect(MARGIN_X, y - row_h, col_w, row_h, c_surface, c_border, 0.6)
        canvas.text(MARGIN_X + 12, y - 16, left_label, size=8.5, bold=True, color=c_muted)
        canvas.text(MARGIN_X + 12, y - 33, left_val, size=11.5, bold=True, color=c_ink)

        rx = MARGIN_X + col_w + 12.0
        canvas.fill_and_stroke_rect(rx, y - row_h, col_w, row_h, c_surface, c_border, 0.6)
        canvas.text(rx + 12, y - 16, right_label, size=8.5, bold=True, color=c_muted)
        canvas.text(rx + 12, y - 33, right_val, size=11.5, bold=True, color=c_ink)

        y -= row_h + 10.0

    y -= 14.0

    # Section 2 : Températures enregistrées
    canvas.text(MARGIN_X, y, "TEMPÉRATURES ENREGISTRÉES", size=10, bold=True, color=c_brand)
    y -= 8
    canvas.line(MARGIN_X, y, PAGE_WIDTH - MARGIN_X, y, c_border, 0.8)
    y -= 14

    card_h = 64.0
    # Température minimale
    canvas.fill_and_stroke_rect(MARGIN_X, y - card_h, col_w, card_h, c_temp_min_bg, (0.749, 0.859, 0.996), 0.8)
    canvas.text(MARGIN_X + 14, y - 20, "TEMPÉRATURE MINIMALE", size=8.5, bold=True, color=c_temp_min_fg)
    canvas.text(MARGIN_X + 14, y - 47, f"{incident.temperature_min} °C", size=21, bold=True, color=c_temp_min_fg)

    # Température maximale
    rx = MARGIN_X + col_w + 12.0
    canvas.fill_and_stroke_rect(rx, y - card_h, col_w, card_h, c_temp_max_bg, (0.992, 0.729, 0.455), 0.8)
    canvas.text(rx + 14, y - 20, "TEMPÉRATURE MAXIMALE", size=8.5, bold=True, color=c_temp_max_fg)
    canvas.text(rx + 14, y - 47, f"{incident.temperature_max} °C", size=21, bold=True, color=c_temp_max_fg)

    y -= card_h + 26.0

    # Section 3 : Opérateurs ayant acquitté et leurs messages
    canvas.text(MARGIN_X, y, "OPÉRATEURS AYANT ACQUITTÉ & MESSAGES", size=10, bold=True, color=c_brand)
    y -= 8
    canvas.line(MARGIN_X, y, PAGE_WIDTH - MARGIN_X, y, c_border, 0.8)
    y -= 16

    def ensure_space(needed_h):
        nonlocal y
        if y - needed_h < 58.0:
            canvas.new_page()
            y = PAGE_HEIGHT - 54.0
            canvas.text(
                MARGIN_X, y,
                f"Incident #{incident.id} — Suite des acquittements",
                size=10, bold=True, color=c_brand,
            )
            y -= 8
            canvas.line(MARGIN_X, y, PAGE_WIDTH - MARGIN_X, y, c_border, 0.8)
            y -= 16

    if not operateurs_acquittes:
        box_h = 46.0
        ensure_space(box_h)
        canvas.fill_and_stroke_rect(MARGIN_X, y - box_h, CONTENT_WIDTH, box_h, c_danger_bg, (0.988, 0.647, 0.647), 0.7)
        canvas.text(
            MARGIN_X + 14, y - 27,
            "Aucun opérateur n'a encore acquitté cet incident.",
            size=10.5, color=c_danger,
        )
        y -= box_h + 14.0
    else:
        line_h = 14.0
        bottom_limit = 58.0
        fresh_page_top = PAGE_HEIGHT - 54.0 - 24.0
        max_card_h = fresh_page_top - bottom_limit

        for op in operateurs_acquittes:
            msg_text = op["message"] or "(Aucun message laissé)"
            msg_lines = _wrap_text(msg_text, CONTENT_WIDTH - 28.0, 10.0)
            remaining = list(msg_lines)
            first_chunk = True

            while remaining:
                full_h = 42.0 + len(remaining) * line_h + 10.0
                if first_chunk and full_h <= max_card_h and (y - full_h) < bottom_limit:
                    ensure_space(full_h)

                available_h = y - bottom_limit
                max_lines_here = int((available_h - 52.0) // line_h)
                if max_lines_here < 1:
                    canvas.new_page()
                    y = PAGE_HEIGHT - 54.0
                    canvas.text(
                        MARGIN_X, y,
                        f"Incident #{incident.id} — Suite des acquittements",
                        size=10, bold=True, color=c_brand,
                    )
                    y -= 8
                    canvas.line(MARGIN_X, y, PAGE_WIDTH - MARGIN_X, y, c_border, 0.8)
                    y -= 16
                    available_h = y - bottom_limit
                    max_lines_here = max(1, int((available_h - 52.0) // line_h))

                chunk = remaining[:max_lines_here]
                remaining = remaining[max_lines_here:]
                box_h = 42.0 + len(chunk) * line_h + 10.0

                canvas.fill_and_stroke_rect(MARGIN_X, y - box_h, CONTENT_WIDTH, box_h, c_surface, c_border, 0.7)
                canvas.fill_rect(MARGIN_X, y - box_h, 4.0, box_h, c_success)

                title_suffix = "" if first_chunk else " (suite)"
                ack_time_suffix = f" — {op['ack_at_str']}" if op.get("ack_at_str") and first_chunk else ""
                title = f"{op['code']} — {op['nom']} ({op['role_display']}){ack_time_suffix}{title_suffix}"
                canvas.text(MARGIN_X + 14, y - 19, title, size=10.5, bold=True, color=c_ink)
                canvas.fill_rect(PAGE_WIDTH - MARGIN_X - 72, y - 25, 62, 16, c_success_bg)
                canvas.text(PAGE_WIDTH - MARGIN_X - 41, y - 20, "Acquitté", size=7.8, bold=True, color=c_success, align="center")

                canvas.line(MARGIN_X + 14, y - 30, PAGE_WIDTH - MARGIN_X - 14, y - 30, (0.90, 0.91, 0.93), 0.5)

                msg_y = y - 46.0
                msg_color = c_secondary if op["message"] else c_muted
                for ln in chunk:
                    canvas.text(MARGIN_X + 14, msg_y, ln, size=10, color=msg_color)
                    msg_y -= line_h

                y -= box_h + 12.0
                first_chunk = False

    if operateurs_en_attente:
        pending_labels = ", ".join(f"{op['code']} ({op['nom']})" for op in operateurs_en_attente)
        pending_lines = _wrap_text(f"En attente d'acquittement : {pending_labels}", CONTENT_WIDTH - 20.0, 9.0)
        pending_h = 18.0 + len(pending_lines) * 13.0
        ensure_space(pending_h)
        canvas.fill_and_stroke_rect(MARGIN_X, y - pending_h, CONTENT_WIDTH, pending_h, c_white, c_border, 0.5)
        py = y - 17.0
        for ln in pending_lines:
            canvas.text(MARGIN_X + 10, py, ln, size=9, color=c_muted)
            py -= 13.0

    return canvas.build()
