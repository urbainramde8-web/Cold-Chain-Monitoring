import re
from pathlib import Path

import joblib
import pandas as pd
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from DHT.ml import training
from DHT.ml.features import (
    DEFAULT_DEVICE_ID,
    STEP_MIN,
    check_csv_db_consistency,
    load_csv,
    load_df,
)
from DHT.models import Seuils


class Command(BaseCommand):
    help = "Entraîne les modèles de prévision de température (+2 h)."

    def add_arguments(self, parser):
        parser.add_argument("--csv", required=True)
        parser.add_argument("--device-id", default=DEFAULT_DEVICE_ID)
        parser.add_argument("--extended", action="store_true")
        parser.add_argument("--with-db", action="store_true")

    def handle(self, *args, **options):
        device_id = options["device_id"]
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", device_id):
            raise CommandError("device_id invalide pour un nom de fichier.")
        try:
            self._train(device_id, options)
        except (ValueError, FileNotFoundError) as exc:
            raise CommandError(str(exc)) from exc

    def _train(self, device_id, options):
        csv_df = load_csv(options["csv"], device_id=device_id)
        db_df = load_df(device_id)
        for warning in check_csv_db_consistency(csv_df, db_df):
            self.stdout.write(self.style.WARNING(warning))

        sources = [csv_df]
        if options["with_db"]:
            if len(db_df) < 2:
                self.stdout.write(self.style.WARNING("Base vide pour cet appareil : CSV seul."))
            else:
                sources.append(db_df)

        # Chaque source est découpée 80/20 séparément
        parts = [list(training.build_dataset(df, STEP_MIN)) for df in sources]
        x, y, meta = (pd.concat(p, ignore_index=True) for p in zip(*parts))
        core = training.fit_models(x, y, meta["train"])

        # Comparaison sur le test du CSV (la base n'a pas les capteurs étendus)
        cx, cy, cmeta = parts[0]
        test = cmeta["test"]
        true, temp = cy[test], cmeta.loc[test, "temp"]
        preds = {"persistance": true * 0.0, "base": training.predict_deltas(core, cx[test])}
        if options["extended"]:
            ex, ey, emeta = training.build_dataset(csv_df, STEP_MIN, extended=True)
            ext = training.fit_models(ex, ey, emeta["train"])
            preds["etendu"] = training.predict_deltas(ext, ex[emeta["test"]]).set_axis(true.index)

        table = pd.DataFrame({name: training.mae(p, true) for name, p in preds.items()})
        table.index.name = "horizon (min)"
        self.stdout.write(f"\nMAE (°C), {len(true)} points de test\n{table.round(3)}")
        last = table.iloc[-1]
        self.stdout.write(self.style.SUCCESS(
            f"\n>>> MAE à +{table.index[-1]} min : "
            + ", ".join(f"{k} = {v:.3f}" for k, v in last.items())
        ))

        seuils, _ = Seuils.objects.get_or_create(pk=1)
        low, high = seuils.low_limit, seuils.high_limit
        for name, pred in preds.items():
            if name == "persistance":
                continue
            scores = training.breach_scores(pred, true, temp, low, high)
            self.stdout.write(f"Dépassements [{low} ; {high}] °C, modèle {name} : {scores}")
            if not scores["reels"]:
                self.stdout.write(self.style.WARNING(
                    "Aucun dépassement réel dans le test : la détection n'est pas évaluée."
                ))

        # Modèles finaux sur toutes les données
        self._save("core", device_id, training.fit_models(x, y, x.index >= 0), x.columns)
        if options["extended"]:
            self._save("extended", device_id, training.fit_models(ex, ey, ex.index >= 0), ex.columns)

    def _save(self, kind, device_id, models, columns):
        folder = Path(getattr(settings, "MODELS_DIR", settings.BASE_DIR / "models"))
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"forecast_{kind}_{device_id}.joblib"
        bundle = {"models": models, "columns": list(columns), "step_min": STEP_MIN, "target": "delta"}
        joblib.dump(bundle, path)
        self.stdout.write(f"Modèle enregistré : {path}")
