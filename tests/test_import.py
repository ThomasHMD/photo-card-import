#!/usr/bin/env python3
"""Tests de import-cartes.py sur de fausses cartes (de simples dossiers avec un DCIM).

Ils ne touchent jamais un vrai volume, la vraie destination ni l'état de la machine : chaque test a ses réglages
(IMPORT_CARTES_CONFIG), son état (IMPORT_CARTES_ETAT) et passe ses cartes en argument. La commande « menu », qui
regarde les vrais volumes de /Volumes, n'est jamais lancée ici. Il faut exiftool (brew install exiftool).

  python3 tests/test_import.py
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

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
        env = dict(os.environ, IMPORT_CARTES_CONFIG=str(self.config), IMPORT_CARTES_ETAT=str(self.t / "etat"),
                   HOME=str(self.t / "home"))  # faux dossier personnel : le dépôt par défaut reste dans le test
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

    # ------------------------------------------------------------------------------------------------ même nom, même taille

    def jumelles(self) -> tuple[bytes, bytes]:
        """Une photo importée, puis une autre de même nom et même taille (compteur repassé), prise un autre jour."""
        a = self.photo("CARTE", "DSC_0001.JPG", note="AAAA")
        premiere = a.read_bytes()
        self.importer("CARTE")
        b = self.photo("CARTE", "DSC_0001.JPG", note="BBBB", date="2026:11:09 11:00:00")
        seconde = b.read_bytes()
        self.assertEqual(len(premiere), len(seconde))
        self.assertNotEqual(premiere, seconde)
        return premiere, seconde

    def test_meme_nom_meme_taille_contenu_different_les_deux_gardees(self):
        self.regler(vider_la_carte=False)
        premiere, seconde = self.jumelles()
        r = self.importer("CARTE")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.dans("2026-11-09_D750"), ["DSC_0001.JPG", "DSC_0001_2.JPG"])
        self.assertEqual((self.dest / "2026-11-09_D750" / "DSC_0001.JPG").read_bytes(), premiere)
        self.assertEqual((self.dest / "2026-11-09_D750" / "DSC_0001_2.JPG").read_bytes(), seconde)
        self.assertIn("2026-11-09_D750/DSC_0001_2.JPG", self.journal.read_text(encoding="utf-8"))
        self.assertIn("contenu différent", (self.t / "etat" / "logs" / "import-cartes.log").read_text(encoding="utf-8"))
        r = self.importer("CARTE")  # carte rebranchée : rien de neuf
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.dans("2026-11-09_D750"), ["DSC_0001.JPG", "DSC_0001_2.JPG"])
        self.assertEqual(len(self.journal.read_text(encoding="utf-8").splitlines()), 3)

    def test_meme_nom_meme_taille_autre_jour_copiee_dans_son_dossier(self):
        self.photo("CARTE", "DSC_0001.JPG", note="AAAA")
        self.importer("CARTE")
        self.photo("CARTE", "DSC_0001.JPG", note="BBBB", date="2026:11:12 10:00:00")
        r = self.importer("CARTE")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.dans("2026-11-12_D750"), ["DSC_0001.JPG"])
        self.assertEqual(self.sur_la_carte("CARTE"), [])

    def test_meme_contenu_deja_la_puis_rien_de_neuf(self):
        self.regler(vider_la_carte=False)
        f = self.photo("CARTE", "DSC_0001.JPG")
        pose = self.dest / "a-la-main"
        pose.mkdir(parents=True)
        shutil.copy2(f, pose / f.name)
        for _ in range(2):  # premier branchement, puis carte rebranchée
            r = self.importer("CARTE")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertEqual([p.relative_to(self.dest).as_posix() for p in self.dest.rglob("*.JPG")],
                             ["a-la-main/DSC_0001.JPG"])
        self.assertEqual(len(self.journal.read_text(encoding="utf-8").splitlines()), 2)

    def test_deja_en_2_le_journal_note_le_bon_fichier(self):
        self.photo("CARTE", "DSC_0001.JPG", note="AAAA")
        self.importer("CARTE")
        g = self.photo("CARTE", "DSC_0001.JPG", note="BBBB", date="2026:11:09 11:00:00")
        shutil.copy2(g, self.dest / "2026-11-09_D750" / "DSC_0001_2.JPG")  # posée sans être au journal
        r = self.importer("CARTE")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.dans("2026-11-09_D750"), ["DSC_0001.JPG", "DSC_0001_2.JPG"])
        self.assertTrue(self.journal.read_text(encoding="utf-8").splitlines()[-1].split("\t")[5].endswith("_2.JPG"))
        self.assertEqual(self.sur_la_carte("CARTE"), [])

    # ------------------------------------------------------------------------------------------------ dépôt dangereux

    def temoins(self, *dossiers: Path) -> list[Path]:
        res = []
        for d in dossiers:
            d.mkdir(parents=True, exist_ok=True)
            res.append(d / "temoin.txt")
            res[-1].write_text("à moi", encoding="utf-8")
        return res

    def verifier_temoins(self, temoins: list[Path]):
        self.assertEqual([str(p) for p in temoins if not p.exists()], [], "fichiers supprimés")

    def refus(self, depot: str):
        temoins = self.temoins(self.t, self.t / "home", self.dest, self.dest / "ancien")
        self.regler(depot=depot)
        self.photo("CARTE", "DSC_0001.JPG")
        r = self.importer("CARTE")
        self.verifier_temoins(temoins)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(self.sur_la_carte("CARTE"), ["DSC_0001.JPG"])
        self.assertEqual(self.dans("2026-11-09_D750"), [])
        self.assertIn("Réglage « depot » refusé", (self.t / "etat" / "logs" / "import-cartes.log").read_text(encoding="utf-8"))

    def test_depot_dossier_personnel_refuse(self):
        self.refus("~")

    def test_depot_parent_de_la_destination_refuse(self):
        self.refus(str(self.t))

    def test_depot_destination_refuse(self):
        self.refus(str(self.dest))

    def test_depot_vide_ou_point_ne_supprime_rien(self):
        temoins = self.temoins(self.t, self.t / "home", self.t / "home" / ".import-cartes-depot", self.dest)
        for depot in ("", "."):
            self.regler(depot=depot)
            self.photo("CARTE", "DSC_0001.JPG", note=depot or "vide", date=f"2026:11:09 1{len(depot)}:00:00")
            r = self.importer("CARTE")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.verifier_temoins(temoins)

    def test_depot_existant_seul_le_sous_dossier_de_l_outil_est_vide(self):
        temoins = self.temoins(self.t / "depot", self.t / "depot" / "20260101-000000")
        reste = self.temoins(self.t / "depot" / "import-cartes-passages" / "20260101-000000")[0]
        self.photo("CARTE", "DSC_0001.JPG")
        r = self.importer("CARTE")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.verifier_temoins(temoins)
        self.assertFalse(reste.exists())  # reste d'un import interrompu : effacé

    def sur_un_faux_disque(self, depot):
        """Charge le script avec une destination sur un faux volume (t/disque) et rend ce que depot_local() donne,
        après le ménage qu'en ferait importer(). Rien n'est lancé sur un vrai volume."""
        disque = self.t / "disque"
        self.regler(depot=depot, destination=str(disque / "Photos" / "Import"))
        env = {"IMPORT_CARTES_CONFIG": str(self.config), "IMPORT_CARTES_ETAT": str(self.t / "etat"),
               "HOME": str(self.t / "home")}
        vrai, faux = os.path.ismount, os.path.realpath(disque)
        with mock.patch.dict(os.environ, env), mock.patch.object(sys, "dont_write_bytecode", True):
            spec = importlib.util.spec_from_file_location("import_cartes_test", SCRIPT)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            with mock.patch("os.path.ismount", lambda p: os.path.realpath(p) == faux or vrai(p)):
                try:
                    d = module.depot_local()
                except Exception as e:
                    return e
                # Garde-fou du test lui-même : jamais de ménage hors du dossier du test.
                self.assertTrue(os.path.realpath(d).startswith(os.path.realpath(self.t) + os.sep), d)
                module.vider_depot(d)
                return d

    def test_disque_externe_racine_et_parents_refuses(self):
        disque = self.t / "disque"
        temoins = self.temoins(disque, disque / "Photos", disque / "Photos" / "Import", disque / "Autre")
        for depot in (".", "..", str(disque), str(disque / "Photos")):
            res = self.sur_un_faux_disque(depot)
            self.verifier_temoins(temoins)
            self.assertEqual(type(res).__name__, "DepotRefuse", f"depot={depot!r} : {res}")

    def test_disque_externe_vide_prend_le_defaut(self):
        disque = self.t / "disque"
        temoins = self.temoins(disque, disque / "Photos" / "Import", disque / ".import-cartes-depot")
        res = self.sur_un_faux_disque("")
        self.verifier_temoins(temoins)
        self.assertEqual(res, disque / ".import-cartes-depot" / "import-cartes-passages")

    # ------------------------------------------------------------------------------------------------ pannes et collisions

    def environnement(self) -> dict:
        return {"IMPORT_CARTES_CONFIG": str(self.config), "IMPORT_CARTES_ETAT": str(self.t / "etat"),
                "HOME": str(self.t / "home")}

    def charger(self):
        """Le script chargé dans le test (mêmes réglages et état isolés), pour provoquer une panne au bon moment."""
        with mock.patch.dict(os.environ, self.environnement()), mock.patch.object(sys, "dont_write_bytecode", True):
            spec = importlib.util.spec_from_file_location("import_cartes_test", SCRIPT)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
        return module

    def journal_texte(self) -> str:
        return (self.t / "etat" / "logs" / "import-cartes.log").read_text(encoding="utf-8")

    def test_panne_avant_la_copie_journalisee_et_signalee(self):
        self.photo("CARTE", "DSC_0001.JPG")
        module = self.charger()
        with mock.patch.object(module, "EXIFTOOL", None), mock.patch.object(sys, "stderr"):
            self.assertEqual(module.main(["x", "importer", str(self.t / "CARTE")]), 1)
        dernier = json.loads((self.t / "etat" / "dernier.json").read_text(encoding="utf-8"))
        self.assertIn("exiftool introuvable", dernier["erreurs"][0])
        self.assertIn("RuntimeError", self.journal_texte())
        self.assertFalse((self.t / "etat" / "progression.json").exists())
        self.assertEqual(self.sur_la_carte("CARTE"), ["DSC_0001.JPG"])

    def test_cible_apparue_pendant_la_copie_bis_existant_jamais_ecrase(self):
        f = self.photo("CARTE", "DSC_0001.JPG")
        octets = f.read_bytes()
        jour = self.dest / "2026-11-09_D750"
        module = self.charger()
        vraie = module.copier_verifie

        def copie(src, dst):
            vraie(src, dst)
            jour.mkdir(parents=True, exist_ok=True)
            (jour / "DSC_0001.JPG").write_bytes(octets)
            (jour / "DSC_0001_bis.JPG").write_bytes(b"autre")
            (jour / "DSC_0001_bis2.JPG").write_bytes(b"encore une autre")

        with mock.patch.object(module, "copier_verifie", copie):
            self.assertEqual(module.importer([self.t / "CARTE"]), 0)
        self.assertEqual((jour / "DSC_0001.JPG").read_bytes(), octets)
        self.assertEqual((jour / "DSC_0001_bis.JPG").read_bytes(), b"autre")
        self.assertEqual((jour / "DSC_0001_bis2.JPG").read_bytes(), b"encore une autre")
        self.assertEqual((jour / "DSC_0001_bis3.JPG").read_bytes(), octets)
        self.assertEqual(self.sur_la_carte("CARTE"), [])

    def test_tampon_reste_dans_un_depot_dans_la_destination_photo_recopiee(self):
        f = self.photo("CARTE", "DSC_0001.JPG")
        octets = f.read_bytes()
        reste = self.dest / "tampons" / "import-cartes-passages" / "20260101-000000" / "00000" / "DSC_0001.JPG"
        reste.parent.mkdir(parents=True)
        shutil.copy2(f, reste)
        self.regler(depot=str(self.dest / "tampons"))
        r = self.importer("CARTE")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse(reste.exists())
        self.assertEqual((self.dest / "2026-11-09_D750" / "DSC_0001.JPG").read_bytes(), octets)
        self.assertIn("2026-11-09_D750/DSC_0001.JPG", self.journal.read_text(encoding="utf-8"))
        self.assertNotIn("tampons", self.journal.read_text(encoding="utf-8"))
        self.assertEqual(self.sur_la_carte("CARTE"), [])

    def erreur_de_lecture_de_la_carte(self):
        """Importe CARTE en direct : erreur comptée et notifiée, carte pas éjectée, photo lisible importée."""
        self.regler(ejecter_apres_import=True)
        module = self.charger()
        with mock.patch.object(module, "ejecter") as ejecter, mock.patch.object(module, "notifier") as notifier:
            self.assertEqual(module.importer([self.t / "CARTE"]), 1)
        ejecter.assert_not_called()
        self.assertIn("1 erreur", notifier.call_args.args[0])
        self.assertEqual(self.dans("2026-11-09_D750"), ["DSC_0001.JPG"])
        dernier = json.loads((self.t / "etat" / "dernier.json").read_text(encoding="utf-8"))
        self.assertEqual(len(dernier["erreurs"]), 1)
        self.assertIn("illisible", self.journal_texte())

    def test_fichier_de_carte_sans_stat_compte_en_erreur(self):
        self.photo("CARTE", "DSC_0001.JPG")
        (self.t / "CARTE" / "DCIM" / "100TEST" / "DSC_0002.JPG").symlink_to(self.t / "nulle-part")
        r = self.importer("CARTE", simulation=True)
        self.assertIn("Erreur : DSC_0002.JPG", r.stdout)
        self.erreur_de_lecture_de_la_carte()

    def test_dossier_de_carte_illisible_compte_en_erreur(self):
        self.photo("CARTE", "DSC_0001.JPG")
        ferme = self.t / "CARTE" / "DCIM" / "101TEST"
        ferme.mkdir()
        ferme.chmod(0)
        try:
            self.erreur_de_lecture_de_la_carte()
        finally:
            ferme.chmod(0o755)

    def test_journal_copie_deplacee_le_bon_homonyme_est_retrouve(self):
        self.regler(vider_la_carte=False)
        self.photo("CARTE", "DSC_0001.JPG", note="AAAA")
        self.importer("CARTE")
        range_ = self.dest / "range"
        range_.mkdir()
        (self.dest / "2026-11-09_D750" / "DSC_0001.JPG").rename(range_ / "DSC_0001.JPG")
        leurre = self.photo("LEURRE", "DSC_0001.JPG", note="BBBB")
        shutil.copy2(leurre, self.dest / "DSC_0001.JPG")  # à la racine : indexé avant « range »
        self.assertEqual(leurre.stat().st_size, (range_ / "DSC_0001.JPG").stat().st_size)
        self.regler(vider_la_carte=True)
        r = self.importer("CARTE")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.sur_la_carte("CARTE"), [])

    def test_depot_impossible_a_vider_notifie_et_rien_ne_bouge(self):
        self.photo("CARTE", "DSC_0001.JPG")
        dehors = self.temoins(self.t / "ailleurs")
        sous_depot = self.t / "depot" / "import-cartes-passages"
        sous_depot.mkdir(parents=True)
        (sous_depot / "lien").symlink_to(self.t / "ailleurs")
        module = self.charger()
        with mock.patch.object(module, "notifier") as notifier:
            self.assertEqual(module.importer([self.t / "CARTE"]), 1)
        self.assertIn("Dépôt impossible à nettoyer", notifier.call_args.args[0])
        self.verifier_temoins(dehors)
        self.assertEqual(self.sur_la_carte("CARTE"), ["DSC_0001.JPG"])
        self.assertEqual(self.dans("2026-11-09_D750"), [])
        self.assertFalse(self.journal.exists())
        self.assertFalse((self.t / "etat" / "progression.json").exists())

    def test_sous_depot_en_lien_refuse(self):
        dehors = self.temoins(self.t / "ailleurs")
        (self.t / "depot").mkdir()
        (self.t / "depot" / "import-cartes-passages").symlink_to(self.t / "ailleurs")
        self.photo("CARTE", "DSC_0001.JPG")
        r = self.importer("CARTE")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.verifier_temoins(dehors)
        self.assertEqual(self.sur_la_carte("CARTE"), ["DSC_0001.JPG"])
        self.assertEqual(self.dans("2026-11-09_D750"), [])
        self.assertIn("est un lien", self.journal_texte())

    def test_simulation_annonce_le_refus_du_depot_sans_rien_ecrire(self):
        self.regler(depot=str(self.dest))
        self.photo("CARTE", "DSC_0001.JPG")
        r = self.importer("CARTE", simulation=True)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("Réglage « depot » refusé", r.stdout)
        self.assertFalse(self.dest.exists())
        self.assertFalse(self.journal.exists())
        self.assertFalse((self.t / "etat" / "logs").exists())
        self.assertFalse((self.t / "etat" / "dernier.json").exists())

    def test_fichier_de_carte_illisible_jamais_tenu_pour_deja_la(self):
        f = self.photo("CARTE", "DSC_0001.JPG")
        pose = self.dest / "a-la-main"
        pose.mkdir(parents=True)
        shutil.copy2(f, pose / f.name)
        mode = f.stat().st_mode
        f.chmod(0)
        try:
            r = self.importer("CARTE")
        finally:
            f.chmod(mode)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(self.sur_la_carte("CARTE"), ["DSC_0001.JPG"])
        self.assertFalse(self.journal.exists())

    def test_fichier_de_destination_illisible_jamais_tenu_pour_identique(self):
        f = self.photo("CARTE", "DSC_0001.JPG")
        octets = f.read_bytes()
        jour = self.dest / "2026-11-09_D750"
        jour.mkdir(parents=True)
        shutil.copy2(f, jour / f.name)
        mode = (jour / f.name).stat().st_mode
        (jour / f.name).chmod(0)
        try:
            r = self.importer("CARTE")
        finally:
            (jour / f.name).chmod(mode)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.dans("2026-11-09_D750"), ["DSC_0001.JPG", "DSC_0001_2.JPG"])
        self.assertEqual((jour / "DSC_0001_2.JPG").read_bytes(), octets)
        self.assertEqual(self.sur_la_carte("CARTE"), [])

    def test_deux_homonymes_differents_dans_le_meme_passage(self):
        a = self.photo("SLOT1", "DSC_0001.JPG", note="AAAA")
        b = self.photo("SLOT2", "DSC_0001.JPG", note="BBBB", date="2026:11:09 11:00:00")
        attendus = [a.read_bytes(), b.read_bytes()]
        self.assertEqual(len(attendus[0]), len(attendus[1]))
        r = self.importer("SLOT1", "SLOT2")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        jour = self.dest / "2026-11-09_D750"
        self.assertEqual(self.dans("2026-11-09_D750"), ["DSC_0001.JPG", "DSC_0001_2.JPG"])
        self.assertEqual([(jour / n).read_bytes() for n in self.dans("2026-11-09_D750")], attendus)
        self.assertEqual(self.sur_la_carte("SLOT1") + self.sur_la_carte("SLOT2"), [])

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
