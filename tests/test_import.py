#!/usr/bin/env python3
"""Tests de import-cartes.py sur de fausses cartes (de simples dossiers avec un DCIM).

Ils ne touchent jamais un vrai volume, la vraie destination ni l'état de la machine : chaque test a ses réglages
(IMPORT_CARTES_CONFIG), son état (IMPORT_CARTES_ETAT) et passe ses cartes en argument. La commande « menu », qui
regarde les vrais volumes de /Volumes, n'est jamais lancée ici. Il faut exiftool (brew install exiftool).

  python3 tests/test_import.py
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "import-cartes.py"
EXIFTOOL = shutil.which("exiftool", path="/opt/homebrew/bin:/usr/local/bin:" + os.environ.get("PATH", ""))
# Un JPEG valide de 1 × 1 pixel : exiftool y écrit ensuite la marque, le modèle et la date de prise de vue.
JPEG = bytes.fromhex(
    "FFD8FFE000104A46494600010100000100010000FFDB004300030202020203020202030303030406040404040408060605060908"
    "0A0A090809090A0C0F0C0A0B0E0B09090D110D0E0F101011100A0C12131210130F101010FFC9000B080001000101011100FFCC00"
    "0600101005FFDA0008010100003F00D2CF20FFD9")


@unittest.skipUnless(EXIFTOOL, "exiftool introuvable (brew install exiftool)")
class ImportCartes(unittest.TestCase):
    def setUp(self):
        self.t = Path(tempfile.mkdtemp(prefix="import-cartes-test-"))
        self.dest = self.t / "dest"
        conf = self.t / "conf"
        conf.mkdir()
        self.config = conf / "appareils.json"
        # Destination relative au fichier de réglages, journal par défaut (conf/journal/importes.tsv).
        self.regler(vider_la_carte=True)
        self.journal = conf / "journal" / "importes.tsv"

    def tearDown(self):
        shutil.rmtree(self.t, ignore_errors=True)

    def regler(self, **reglages):
        base = {"destination": "../dest", "depot": str(self.t / "depot"), "notifications": False,
                "vider_la_carte": True, "ejecter_apres_import": False, "volumes_ignores": [],
                "appareils": [{"marque": "NIKON", "modele": "D750", "nom": "D750"}],
                "extensions_photo": ["jpg", "nef"], "extensions_video": ["mov"]}
        base.update(reglages)
        self.config.write_text(json.dumps(base), encoding="utf-8")

    def photo(self, carte: str, nom: str, modele="NIKON D750", date="2026:11:09 10:00:00", note="") -> Path:
        f = self.t / carte / "DCIM" / "100TEST" / nom
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(JPEG)
        marque = modele.split()[0]
        subprocess.run([EXIFTOOL, "-q", "-overwrite_original", f"-Make={marque}", f"-Model={modele}",
                        f"-DateTimeOriginal={date}", f"-Comment={note or nom}", str(f)], check=True)
        return f

    def rush(self, carte: str, nom: str, modele="FUJIFILM X-T4") -> Path:
        """« Vidéo » : un JPEG avec ses EXIF, renommé en .MOV après coup (exiftool lit le contenu, pas l'extension)."""
        f = self.photo(carte, Path(nom).stem + ".JPG", modele=modele)
        return f.rename(f.with_name(nom))

    def importer(self, *cartes: str, simulation=False) -> subprocess.CompletedProcess:
        env = dict(os.environ, IMPORT_CARTES_CONFIG=str(self.config), IMPORT_CARTES_ETAT=str(self.t / "etat"))
        args = [sys.executable, "-I", str(SCRIPT), "importer"] + (["--simulation"] if simulation else [])
        return subprocess.run(args + [str(self.t / c) for c in cartes], env=env, capture_output=True, text=True)

    def sur_la_carte(self, carte: str) -> list[str]:
        return sorted(p.name for p in (self.t / carte / "DCIM").rglob("*") if p.is_file())

    def dans(self, dossier: str) -> list[str]:
        d = self.dest / dossier
        return sorted(p.name for p in d.iterdir()) if d.is_dir() else []

    # ------------------------------------------------------------------------------------------------

    def test_copie_par_jour_et_appareil_puis_carte_videe(self):
        a = self.photo("CARTE", "DSC_0001.JPG")
        b = self.photo("CARTE", "DSC_0002.JPG", date="2026:11:08 18:30:00")
        c = self.photo("CARTE", "IMG_0003.JPG", modele="FUJIFILM X-Pro9")
        octets = {f.name: f.read_bytes() for f in (a, b, c)}
        r = self.importer("CARTE")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.dans("2026-11-09_D750"), ["DSC_0001.JPG"])
        self.assertEqual(self.dans("2026-11-08_D750"), ["DSC_0002.JPG"])
        self.assertEqual(self.dans("2026-11-09_FUJIFILMXPro9"), ["IMG_0003.JPG"])  # appareil inconnu : modèle EXIF
        for dossier in ("2026-11-09_D750", "2026-11-08_D750", "2026-11-09_FUJIFILMXPro9"):
            for n in self.dans(dossier):
                self.assertEqual((self.dest / dossier / n).read_bytes(), octets[n])
        self.assertEqual(self.sur_la_carte("CARTE"), [])
        self.assertEqual(len(self.journal.read_text(encoding="utf-8").splitlines()), 4)  # en-tête + 3
        self.assertEqual(list((self.t / "depot").iterdir()), [])  # dépôt intermédiaire vidé

    def test_rushs_fuji_routes_vers_le_montage(self):
        montage = self.t / "YouTube" / "_EnCours"
        montage.mkdir(parents=True)
        self.regler(routages=[{"marque": "FUJIFILM", "extensions": ["mov"], "destination": str(montage),
                               "dossier": "Rushs {jour}_{appareil}"}],
                    appareils=[{"marque": "FUJIFILM", "modele": "X-T4", "nom": "XT4"}])
        self.photo("CARTE", "DSCF0001.JPG", modele="FUJIFILM X-T4")
        rush = self.rush("CARTE", "DSCF0002.MOV")
        octets = rush.read_bytes()
        r = self.importer("CARTE")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.dans("2026-11-09_XT4"), ["DSCF0001.JPG"])           # la photo : rangement normal
        self.assertEqual((montage / "Rushs 2026-11-09_XT4" / "DSCF0002.MOV").read_bytes(), octets)
        self.assertEqual(self.sur_la_carte("CARTE"), [])
        self.assertIn("../YouTube/_EnCours/Rushs 2026-11-09_XT4/DSCF0002.MOV", self.journal.read_text(encoding="utf-8"))
        self.assertEqual(list((self.t / "depot").iterdir()), [])
        # Rush déplacé à la main dans le dossier de sa vidéo, puis carte rebranchée sans avoir été vidée : pas recopié.
        (montage / "Vidéo 300").mkdir()
        (montage / "Rushs 2026-11-09_XT4" / "DSCF0002.MOV").rename(montage / "Vidéo 300" / "DSCF0002.MOV")
        rush.parent.mkdir(parents=True, exist_ok=True)
        rush.write_bytes(octets)
        r = self.importer("CARTE")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse((montage / "Rushs 2026-11-09_XT4" / "DSCF0002.MOV").exists())
        self.assertEqual(self.sur_la_carte("CARTE"), [])  # copie identique retrouvée : effacé de la carte

    def test_routage_sans_destination_rangement_normal(self):
        self.regler(routages=[{"marque": "FUJIFILM", "extensions": ["mov"], "destination": str(self.t / "absent")}])
        self.rush("CARTE", "DSCF0002.MOV")
        r = self.importer("CARTE")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.dans("2026-11-09_FUJIFILMXT4"), ["DSCF0002.MOV"])
        self.assertFalse((self.t / "absent").exists())

    def test_jamais_deux_fois(self):
        f = self.photo("CARTE", "DSC_0001.JPG")
        garde = f.read_bytes()
        self.importer("CARTE")
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(garde)  # la même photo revient (carte rebranchée sans avoir été vidée)
        r = self.importer("CARTE")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.dans("2026-11-09_D750"), ["DSC_0001.JPG"])
        self.assertEqual(self.sur_la_carte("CARTE"), [])  # sa copie identique est là : effacée

    def test_copie_disparue_reste_sur_la_carte(self):
        self.regler(vider_la_carte=False)
        f = self.photo("CARTE", "DSC_0001.JPG")
        self.importer("CARTE")
        shutil.rmtree(self.dest / "2026-11-09_D750")  # dossier vidé depuis l'import
        self.regler(vider_la_carte=True)
        r = self.importer("CARTE")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(f.exists())  # copie introuvable : jamais effacée
        self.assertFalse((self.dest / "2026-11-09_D750").exists())  # déjà importée : pas recopiée

    def test_homonyme_different_jamais_ecrase(self):
        self.photo("CARTE", "DSC_0001.JPG", note="premiere")
        self.importer("CARTE")
        self.photo("CARTE", "DSC_0001.JPG", note="autre photo, compteur repassé par zéro")
        r = self.importer("CARTE")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.dans("2026-11-09_D750"), ["DSC_0001.JPG", "DSC_0001_2.JPG"])

    def test_double_slot_copie_une_fois(self):
        f = self.photo("SLOT1", "DSC_0001.JPG")
        (self.t / "SLOT2" / "DCIM" / "100TEST").mkdir(parents=True)
        shutil.copy2(f, self.t / "SLOT2" / "DCIM" / "100TEST" / f.name)
        r = self.importer("SLOT1", "SLOT2")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.dans("2026-11-09_D750"), ["DSC_0001.JPG"])
        self.assertEqual(self.sur_la_carte("SLOT1") + self.sur_la_carte("SLOT2"), [])

    def test_carte_gardee_si_vider_desactive(self):
        self.regler(vider_la_carte=False)
        self.photo("CARTE", "DSC_0001.JPG")
        self.importer("CARTE")
        self.assertEqual(self.dans("2026-11-09_D750"), ["DSC_0001.JPG"])
        self.assertEqual(self.sur_la_carte("CARTE"), ["DSC_0001.JPG"])

    def test_simulation_ne_touche_a_rien(self):
        self.photo("CARTE", "DSC_0001.JPG")
        r = self.importer("CARTE", simulation=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("À copier : 1 fichier", r.stdout)
        self.assertEqual(self.sur_la_carte("CARTE"), ["DSC_0001.JPG"])
        self.assertFalse(self.journal.exists())
        self.assertEqual(self.dans("2026-11-09_D750"), [])

    # ------------------------------------------------------------------------------------------------ voyages

    def voyages(self, liste=None, **reglages):
        (self.config.parent / "voyages.json").write_text(json.dumps(
            liste if liste is not None else [{"debut": "2026-11-08", "fin": "2026-11-10", "destination": "Copen/hague: Nord "}]),
            encoding="utf-8")
        self.regler(voyages=dict({"fichier": "voyages.json"}, **reglages))

    def test_voyage_dossier_imbrique_puis_jamais_deux_fois(self):
        self.voyages()
        f = self.photo("CARTE", "DSC_0001.JPG")
        garde = f.read_bytes()
        self.photo("CARTE", "DSC_0002.JPG", date="2026:11:20 10:00:00")  # hors voyage
        r = self.importer("CARTE")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.dans("11-2026-Copen-hague-Nord/2026-11-09_D750"), ["DSC_0001.JPG"])
        self.assertEqual(self.dans("2026-11-20_D750"), ["DSC_0002.JPG"])
        self.assertIn("11-2026-Copen-hague-Nord/2026-11-09_D750/DSC_0001.JPG", self.journal.read_text(encoding="utf-8"))
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(garde)
        r = self.importer("CARTE")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.dans("11-2026-Copen-hague-Nord/2026-11-09_D750"), ["DSC_0001.JPG"])
        self.assertEqual(self.sur_la_carte("CARTE"), [])

    def test_voyage_simulation_et_bornes(self):
        self.voyages([{"debut": "2026-11-09", "fin": "2026-11-09", "destination": "Un"},
                      {"debut": "2026-11-09", "fin": "2026-11-12", "destination": "Deux"}])
        self.photo("CARTE", "DSC_0001.JPG")
        r = self.importer("CARTE", simulation=True)
        self.assertIn("11-2026-Un/2026-11-09_D750", r.stdout)  # chevauchement : le premier
        self.assertFalse(self.dest.exists() and any(self.dest.iterdir()))

    def test_voyage_rush_fuji_non_regroupe(self):
        montage = self.t / "YouTube"
        montage.mkdir()
        self.voyages()
        cfg = json.loads(self.config.read_text(encoding="utf-8"))
        cfg.update(routages=[{"marque": "FUJIFILM", "extensions": ["mov"], "destination": str(montage),
                              "dossier": "Rushs {jour}_{appareil}"}],
                   appareils=[{"marque": "FUJIFILM", "modele": "X-T4", "nom": "XT4"}])
        self.config.write_text(json.dumps(cfg), encoding="utf-8")
        self.photo("CARTE", "DSCF0001.JPG", modele="FUJIFILM X-T4")
        self.rush("CARTE", "DSCF0002.MOV")
        r = self.importer("CARTE")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.dans("11-2026-Copen-hague-Nord/2026-11-09_XT4"), ["DSCF0001.JPG"])
        self.assertEqual([p.name for p in (montage / "Rushs 2026-11-09_XT4").iterdir()], ["DSCF0002.MOV"])

    def test_voyages_actualiser_met_a_jour_le_fichier(self):
        self.voyages([])
        script = self.config.parent / "maj.py"
        script.write_text("import json\njson.dump([{'debut': '2026-11-09', 'fin': '2026-11-09', 'destination': 'Rome'}],"
                          " open('voyages.json', 'w'))\n", encoding="utf-8")
        self.regler(voyages={"fichier": "voyages.json", "actualiser": [sys.executable, "maj.py"]})
        self.photo("CARTE", "DSC_0001.JPG")
        r = self.importer("CARTE")
        self.assertEqual(self.dans("11-2026-Rome/2026-11-09_D750"), ["DSC_0001.JPG"], r.stdout + r.stderr)

    def test_voyages_actualiser_en_echec_ou_trop_lent_import_normal(self):
        for cmd in ([sys.executable, "-c", "import sys; sys.exit(3)"], ["commande-qui-n-existe-pas"],
                    [sys.executable, "-c", "import time; time.sleep(60)"]):  # la dernière : délai de 20 s dépassé
            self.voyages(actualiser=cmd)
            self.photo("CARTE", "DSC_0001.JPG")
            r = self.importer("CARTE")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertEqual(self.dans("11-2026-Copen-hague-Nord/2026-11-09_D750"), ["DSC_0001.JPG"])  # fichier existant gardé
            shutil.rmtree(self.dest)
            self.journal.unlink()

    def test_voyages_fichier_absent_ou_illisible_comportement_normal(self):
        self.regler(voyages={"fichier": "absent.json"})
        self.photo("CARTE", "DSC_0001.JPG")
        self.importer("CARTE")
        self.assertEqual(self.dans("2026-11-09_D750"), ["DSC_0001.JPG"])
        (self.config.parent / "abime.json").write_text("{pas du json", encoding="utf-8")
        self.regler(voyages={"fichier": "abime.json"})
        self.photo("CARTE", "DSC_0002.JPG")
        self.importer("CARTE")
        self.assertEqual(self.dans("2026-11-09_D750"), ["DSC_0001.JPG", "DSC_0002.JPG"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
