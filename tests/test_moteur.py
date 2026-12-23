#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Tests du MOTEUR d'OSC Studio — sans Siril, sans Qt.

    python tests/test_moteur.py

Le moteur est tout ce qui précède la section « INTERFACE » d'OSC_Studio.py : on
ne charge que ce morceau-là, et on remplace Siril par une fausse fonction
`commande` qui note ce qu'on lui demande et échoue quand le test le veut.
Les nuits sont de faux dossiers N.I.N.A. fabriqués dans un dossier temporaire
(des FITS réduits à leur en-tête).
"""

import os
import json
import shutil
import sys
import tempfile
import types
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parent.parent / "OSC_Studio.py"


# Les tests comparent des textes français : on fige la langue du moteur.
os.environ["OSC_STUDIO_LANG"] = "fr"


def charger_moteur():
    texte = SOURCE.read_text(encoding="utf-8")
    coupe = texte.rfind("# ====", 0, texte.index("#  INTERFACE (Siril + Qt)"))
    module = types.ModuleType("osc_moteur")
    module.__file__ = str(SOURCE)
    sys.modules["osc_moteur"] = module      # les dataclasses en ont besoin
    exec(compile(texte[:coupe], str(SOURCE), "exec"), module.__dict__)
    return module


M = charger_moteur()


def faux_fits(chemin: Path, **cles):
    """Un FITS réduit à son en-tête (un bloc de 2880 octets)."""
    cartes = ["SIMPLE  =                    T"]
    for cle, valeur in cles.items():
        cle = cle.replace("_", "-")
        if isinstance(valeur, str):
            cartes.append(f"{cle:<8}= '{valeur}'")
        else:
            cartes.append(f"{cle:<8}= {valeur:>20}")
    cartes.append("END")
    bloc = "".join(c.ljust(80) for c in cartes).ljust(2880)
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_bytes(bloc.encode("ascii"))


def fausse_nuit(racine: Path, lights=6, darks=0, cible="M 81 ? Bode's Galaxy", chaudes=0):
    nuit = racine / "2026-09-23"
    commun = dict(EXPTIME=30.0, GAIN=120, OFFSET=30, XBINNING=1, SET_TEMP=-10.0,
                  INSTRUME="SVBONY SV405CC", FOCALLEN=127.0, XPIXSZ=4.63)
    for i in range(lights):
        temperature = -3.0 if i < chaudes else -9.9
        faux_fits(nuit / "LIGHT" / f"photo_{i:04d}.fits", OBJECT=cible, CCD_TEMP=temperature,
                  OBJCTRA="09 55 33", OBJCTDEC="+69 03 55", **commun)
    for i in range(darks):
        faux_fits(nuit / "DARK" / f"dark_{i:04d}.fits", CCD_TEMP=-10.1, **commun)
    return nuit


class FauxSiril:
    """Remplace `siril.cmd` : note les commandes, échoue sur demande, et écrit
    un fichier quand on lui demande `save <chemin>` (comme le ferait Siril)."""

    def __init__(self, echecs=(), arret_apres=None):
        self.echecs = set(echecs)          # noms de commandes qui doivent échouer
        self.recues = []
        self.arret_apres = arret_apres     # nom de commande après laquelle demander l'arrêt
        self.arret = False

    def __call__(self, *mots):
        self.recues.append(list(mots))
        if mots[0] in self.echecs:
            raise RuntimeError(f"Command '{mots[0]}' failed")
        if mots[0] == "save" and mots[1].startswith('"'):
            Path(mots[1].strip('"') + ".fit").write_bytes(b"image")
        if mots[0] == self.arret_apres:
            self.arret = True

    def noms(self):
        return [m[0] for m in self.recues]


class Base(unittest.TestCase):
    def setUp(self):
        self.racine = Path(tempfile.mkdtemp(prefix="osc_test_"))
        self.addCleanup(shutil.rmtree, self.racine, ignore_errors=True)

    def travail(self, pipeline="color", empilement=None, finition=None, **nuit):
        dossier = fausse_nuit(self.racine, **nuit)
        inv = M.inventorier(dossier)
        groupe = M.grouper(inv.photos["lights"], True, "Cible")[0]
        plan = M.preparer_plan(inv, groupe, set())
        return M.Travail(plan, M.pipeline_par_cle(pipeline), empilement or {}, finition or {})


class Lecture(Base):
    def test_entete_et_cible(self):
        t = self.travail(lights=3)
        ref = t.plan.groupe.reference
        self.assertEqual(ref.pose, 30.0)
        self.assertEqual(ref.gain, 120)
        self.assertEqual(ref.cible, "M 81")            # « ? Bode's Galaxy » retiré
        self.assertEqual(t.plan.nom, "M81")
        self.assertEqual(t.plan.capteur_spcc, "Sony IMX294")

    def test_photos_du_refroidissement_ecartees(self):
        t = self.travail(lights=8, chaudes=2)
        self.assertEqual(len(t.plan.groupe.photos), 6)
        self.assertEqual(len(t.plan.groupe.ecartees), 2)

    def test_darks_de_la_nuit(self):
        t = self.travail(lights=4, darks=5)
        self.assertEqual(len(t.plan.darks), 5)
        self.assertTrue(t.plan.avec_dark)


class Choix(Base):
    def test_choix_perime_remplace_par_le_defaut(self):
        t = self.travail(empilement={"tri": "n'existe plus"}, finition={"etirement": "fort"})
        self.assertEqual(t.empilement["tri"], M.TRI.defaut)
        self.assertEqual(t.finition["etirement"], "fort")
        # un réglage absent du fichier prend sa valeur par défaut
        self.assertEqual(t.finition["gradient"], "ville")

    def test_chaque_pipeline_a_ses_defauts(self):
        nebuleuse = M.pipeline_par_cle("nebula")
        self.assertEqual(nebuleuse.defauts(nebuleuse.finition)["gradient"], "simple")
        self.assertNotIn("couleurs", nebuleuse.defauts(nebuleuse.finition))
        self.assertNotIn("cadrage", nebuleuse.defauts(nebuleuse.empilement))

    def test_cles_uniques_et_defauts_valides(self):
        for p in M.PIPELINES:
            for reglages in (p.empilement, p.finition):
                cles = [r.cle for r in reglages]
                self.assertEqual(len(cles), len(set(cles)))
                for r in reglages:
                    self.assertEqual(r.valide(r.defaut), r.defaut)


class Programme(Base):
    def lignes(self, etapes):
        return [" ".join(c) for e in etapes for c in e.commandes]

    def test_tri_et_recadrage(self):
        t = self.travail(empilement={"tri": "80", "cadrage": "commun"})
        lignes = self.lignes(M.programme_empilement(t))
        self.assertIn("register pp_light -2pass", lignes)
        self.assertIn("seqapplyreg pp_light -filter-wfwhm=80% -framing=min", lignes)

    def test_sans_tri_ni_recadrage(self):
        t = self.travail(empilement={"tri": "toutes", "cadrage": "entier"})
        self.assertIn("seqapplyreg pp_light", self.lignes(M.programme_empilement(t)))

    def test_calibration_avec_darks(self):
        t = self.travail(lights=4, darks=5)
        lignes = self.lignes(M.programme_empilement(t))
        self.assertIn("calibrate light -dark=../masters/dark_stacked -cc=dark -cfa -debayer", lignes)
        self.assertIn("seqapplyreg pp_light -filter-wfwhm=90% -framing=min", lignes)

    def test_ordre_des_filtres(self):
        t = self.travail(finition={"bruit": "fort", "saturation": "forte"})
        noms = [c[0] for e in M.programme_finition(t) for c in e.commandes]
        # le débruitage vient APRÈS l'étirement (avant, il abîme l'image)
        attendu = ["subsky", "platesolve", "spcc", "rmgreen", "autostretch",
                   "denoise", "satu", "savetif", "savejpg"]
        self.assertEqual([n for n in noms if n in attendu], attendu)
        # rmgreen est suivi d'un enregistrer/recharger (défaut de Siril 1.4.4)
        i = noms.index("rmgreen")
        self.assertEqual(noms[i + 1:i + 3], ["save", "load"])

    def test_tout_desactiver(self):
        t = self.travail(finition={"gradient": "aucun", "couleurs": "aucune", "vert": "non",
                                   "bruit": "fort", "etirement": "aucun", "saturation": "forte"})
        noms = [c[0] for e in M.programme_finition(t) for c in e.commandes]
        # ni débruitage ni saturation sans étirement (image linéaire)
        self.assertEqual(noms, ["cd", "load", "savetif", "savejpg", "cd", "close"])

    def test_astrometrie_centree_sur_la_cible(self):
        t = self.travail()
        lignes = self.lignes(M.programme_finition(t))
        self.assertIn("platesolve 09:55:33,+69:03:55 -focal=127 -pixelsize=4.63", lignes)
        self.assertIn('spcc "-oscsensor=Sony IMX294"', lignes)

    def test_nebuleuse(self):
        t = self.travail(pipeline="nebula", empilement={"tri": "90"})
        lignes = self.lignes(M.programme(t))
        self.assertIn("seqextract_HaOIII light -resample=ha", lignes)
        self.assertTrue(any(l.startswith("stack r_Ha_light") and "-filter-wfwhm=90%" in l for l in lignes))
        self.assertFalse(any(l.startswith(("platesolve", "spcc", "seqapplyreg")) for l in lignes))
        self.assertIn("subsky 1", lignes)


class Execution(Base):
    def test_traitement_complet_puis_finition_seule(self):
        t = self.travail(lights=5, darks=3)
        siril = FauxSiril()
        avancement = []
        bilan = M.executer([t], siril, progres=lambda fait, total: avancement.append((fait, total)))
        self.assertTrue(bilan.resultats[0].reussi, bilan.resultats[0].erreur)
        self.assertEqual(bilan.resultats[0].avertissements, [])
        self.assertEqual(avancement[-1][0], avancement[-1][1])          # barre à 100 %
        self.assertTrue((t.plan.travail / M.NOM_SIGNATURE).is_file())
        self.assertTrue((t.plan.travail / M.NOM_RECETTE).is_file())
        self.assertFalse((t.plan.travail / "lights").exists())           # nettoyé
        self.assertEqual(len(list((t.plan.nuit / "LIGHT").iterdir())), 5)  # originaux intacts

        # Mêmes photos, mêmes choix d'empilement, autre finition -> finition seule
        t2 = M.Travail(t.plan, t.pipeline, t.empilement, {"etirement": "fort"})
        self.assertTrue(M.empilement_fait(t2))
        t2.finition_seule = True
        siril2 = FauxSiril()
        bilan2 = M.executer([t2], siril2)
        self.assertTrue(bilan2.resultats[0].reussi)
        self.assertNotIn("stack", siril2.noms())
        self.assertNotIn("register", siril2.noms())
        self.assertIn("autostretch", siril2.noms())

    def test_changer_le_tri_oblige_a_reempiler(self):
        t = self.travail()
        M.executer([t], FauxSiril())
        autre = M.Travail(t.plan, t.pipeline, {"tri": "70"}, {})
        self.assertFalse(M.empilement_fait(autre))

    def test_une_photo_de_plus_oblige_a_reempiler(self):
        t = self.travail(lights=4)
        M.executer([t], FauxSiril())
        self.assertTrue(M.empilement_fait(t))
        nouvelle = self.travail(lights=5)               # même nuit, une photo de plus
        self.assertFalse(M.empilement_fait(nouvelle))

    def test_sans_astrometrie_pas_de_calibration_des_couleurs(self):
        t = self.travail()
        siril = FauxSiril(echecs={"platesolve"})
        r = M.executer([t], siril).resultats[0]
        self.assertTrue(r.reussi)                       # l'image sort quand même
        self.assertNotIn("spcc", siril.noms())
        self.assertNotIn("pcc", siril.noms())
        self.assertEqual(len(r.avertissements), 1)
        self.assertIn("NON calibrées", r.avertissements[0])
        self.assertIn("autostretch", siril.noms())      # la suite continue

    def test_spcc_en_panne_rattrape_par_pcc(self):
        t = self.travail()
        siril = FauxSiril(echecs={"spcc"})
        r = M.executer([t], siril).resultats[0]
        self.assertIn("pcc", siril.noms())
        self.assertTrue(r.reussi)
        self.assertEqual(r.avertissements, [])

    def test_spcc_et_pcc_en_panne(self):
        t = self.travail()
        r = M.executer([t], FauxSiril(echecs={"spcc", "pcc"})).resultats[0]
        self.assertTrue(r.reussi)
        self.assertEqual(len(r.avertissements), 1)

    def test_echec_de_l_empilement(self):
        t = self.travail()
        siril = FauxSiril(echecs={"stack"})
        bilan = M.executer([t], siril)
        self.assertFalse(bilan.resultats[0].reussi)
        self.assertIn("stack", bilan.resultats[0].erreur)
        self.assertNotIn("savetif", siril.noms())
        self.assertFalse(M.empilement_fait(t))
        self.assertFalse((t.plan.travail / "process").exists())

    def test_arret_demande(self):
        t = self.travail()
        siril = FauxSiril(arret_apres="register")
        bilan = M.executer([t], siril, arret=lambda: siril.arret)
        self.assertTrue(bilan.arrete)
        self.assertFalse(bilan.resultats[0].reussi)
        # plus aucun traitement après : seulement le ménage (Siril sort du dossier)
        apres = siril.noms()[siril.noms().index("register") + 1:]
        self.assertEqual(apres, ["close", "cd"])
        self.assertFalse((t.plan.travail / "lights").exists())

    def test_connexion_perdue(self):
        class Coupure(Exception):
            pass

        def commande(*mots):
            if mots[0] == "convert":
                raise Coupure("pipe fermé")
        t = self.travail()
        bilan = M.executer([t], commande, connexion_perdue=(Coupure,))
        self.assertEqual(bilan.connexion_perdue, "pipe fermé")
        self.assertFalse(bilan.resultats[0].reussi)

    def test_finition_seule_sans_image_empilee(self):
        t = self.travail()
        t.finition_seule = True
        r = M.executer([t], FauxSiril()).resultats[0]
        self.assertFalse(r.reussi)
        self.assertIn("refaire l'empilement", r.erreur)

    def test_pas_assez_de_place(self):
        t = self.travail()
        ancien = M.place_libre
        M.place_libre = lambda dossier: 10          # 10 octets libres
        self.addCleanup(setattr, M, "place_libre", ancien)
        siril = FauxSiril()
        r = M.executer([t], siril).resultats[0]
        self.assertFalse(r.reussi)
        self.assertIn("pas assez de place", r.erreur)
        self.assertEqual(siril.noms(), ["close", "cd"])   # aucun traitement lancé, juste le ménage

    def test_deux_series_la_seconde_continue_si_la_premiere_echoue(self):
        nuit = fausse_nuit(self.racine, lights=4)
        for i in range(3):
            faux_fits(nuit / "LIGHT" / f"autre_{i}.fits", OBJECT="M 31", EXPTIME=30.0, GAIN=120,
                      OFFSET=30, XBINNING=1, SET_TEMP=-10.0, CCD_TEMP=-10.0)
        inv = M.inventorier(nuit)
        noms = set()
        travaux = [M.Travail(M.preparer_plan(inv, g, noms), M.PIPELINES[0], {}, {})
                   for g in M.grouper(inv.photos["lights"], True, "Cible")]
        self.assertEqual([t.plan.nom for t in travaux], ["M81", "M31"])
        compteur = {"stack": 0}

        def commande(*mots):
            if mots[0] == "stack":
                compteur["stack"] += 1
                if compteur["stack"] == 1:
                    raise RuntimeError("Command 'stack' failed")
            if mots[0] == "save":
                Path(mots[1].strip('"') + ".fit").write_bytes(b"image")
        bilan = M.executer(travaux, commande)
        self.assertEqual([r.reussi for r in bilan.resultats], [False, True])


class Cadrage(Base):
    def test_zoom_x2_calcule_d_apres_la_taille(self):
        t = self.travail(finition={"zoom": "50"})
        siril = FauxSiril()
        r = M.executer([t], siril, taille=lambda: (4000, 2000)).resultats[0]
        self.assertTrue(r.reussi)
        self.assertIn(["crop", "1000", "500", "2000", "1000"], siril.recues)
        noms = siril.noms()
        self.assertLess(noms.index("spcc"), noms.index("crop"))          # après les couleurs
        self.assertLess(noms.index("crop"), noms.index("autostretch"))   # avant l'étirement
        self.assertLess(noms.index("crop"), noms.index("rmgreen"))       # Siril refuse crop après rmgreen

    def test_image_entiere_par_defaut(self):
        siril = FauxSiril()
        M.executer([self.travail()], siril, taille=lambda: (4000, 2000))
        self.assertNotIn("crop", siril.noms())

    def test_sans_taille_le_cadrage_est_saute_et_signale(self):
        t = self.travail(finition={"zoom": "33"})
        siril = FauxSiril()
        r = M.executer([t], siril).resultats[0]
        self.assertTrue(r.reussi)
        self.assertNotIn("crop", siril.noms())
        self.assertEqual(len(r.avertissements), 1)
        self.assertIn("Cadrage final", r.avertissements[0])

    def test_etirement_en_echec_pas_de_debruitage(self):
        t = self.travail(finition={"bruit": "fort"})
        siril = FauxSiril(echecs={"autostretch"})
        r = M.executer([t], siril).resultats[0]
        self.assertTrue(r.reussi)
        self.assertNotIn("denoise", siril.noms())
        self.assertNotIn("satu", siril.noms())
        self.assertEqual(len(r.avertissements), 1)       # un seul message, pas trois


class ImageCalibreeMiseDeCote(Base):
    def premier_passage(self, **choix):
        t = self.travail(finition=choix)
        siril = FauxSiril()
        self.assertTrue(M.executer([t], siril).resultats[0].reussi)
        return t, siril

    def suite(self, t, echecs=(), **choix):
        t2 = M.Travail(t.plan, t.pipeline, t.empilement, choix)
        t2.finition_seule = M.empilement_fait(t2)
        siril = FauxSiril(echecs=echecs)
        r = M.executer([t2], siril).resultats[0]
        return t2, siril, r

    def test_la_seconde_finition_ne_recalibre_pas(self):
        t, siril = self.premier_passage()
        self.assertIn("spcc", siril.noms())
        self.assertTrue((t.plan.travail / "base_ville_etoiles.fit").is_file())
        _, siril2, r = self.suite(t, etirement="fort", zoom="50")
        self.assertTrue(r.reussi)
        for inutile in ("subsky", "platesolve", "spcc", "stack"):
            self.assertNotIn(inutile, siril2.noms())
        self.assertIn("autostretch", siril2.noms())
        self.assertTrue(any(m[0] == "load" and "base_ville_etoiles" in m[1] for m in siril2.recues))

    def test_changer_le_fond_de_ciel_recalcule(self):
        t, _ = self.premier_passage()
        _, siril2, _ = self.suite(t, gradient="fort")
        self.assertIn("subsky", siril2.noms())
        self.assertIn("spcc", siril2.noms())
        self.assertTrue((t.plan.travail / "base_fort_etoiles.fit").is_file())

    def test_couleurs_ratees_pas_mises_de_cote(self):
        t = self.travail()
        M.executer([t], FauxSiril(echecs={"spcc", "pcc"}))
        self.assertEqual(list(t.plan.travail.glob("base_*")), [])
        # la fois suivante, on retente la calibration
        _, siril2, r = self.suite(t)
        self.assertIn("spcc", siril2.noms())
        self.assertEqual(r.avertissements, [])
        self.assertTrue((t.plan.travail / "base_ville_etoiles.fit").is_file())

    def test_reempiler_ignore_l_image_mise_de_cote(self):
        t, _ = self.premier_passage()
        t3 = M.Travail(t.plan, t.pipeline, t.empilement, {})      # finition_seule = False
        siril = FauxSiril()
        self.assertTrue(M.executer([t3], siril).resultats[0].reussi)
        self.assertIn("stack", siril.noms())
        self.assertIn("spcc", siril.noms())

    def test_rien_a_mettre_de_cote_sans_fond_ni_couleurs(self):
        t, siril = self.premier_passage(gradient="aucun", couleurs="aucune")
        self.assertEqual(list(t.plan.travail.glob("base_*")), [])

    def test_coupure_reconnue(self):
        self.assertTrue(M.ressemble_a_une_coupure(RuntimeError(
            "Error in cmd(): Windows pipe error during receive: (109, 'GetOverlappedResult')")))
        self.assertFalse(M.ressemble_a_une_coupure(RuntimeError("Command 'spcc' failed: Generic error")))


class Divers(Base):
    def test_recette_ssf(self):
        t = self.travail()
        texte = M.programme_en_ssf(M.programme(t))
        self.assertTrue(texte.startswith("requires 1.4.0\n"))
        self.assertIn("(facultatif)", texte)

    def test_signature_stable(self):
        t = self.travail()
        self.assertEqual(json.dumps(M.signature(t)), json.dumps(M.signature(t)))

    def test_place_necessaire(self):
        t = self.travail(lights=4)
        self.assertEqual(M.place_necessaire(t), int(4 * 2880 * M.FACTEUR_DISQUE["color"]))
        t.finition_seule = True
        self.assertEqual(M.place_necessaire(t), 0)


try:
    import numpy as np
except ImportError:                      # l'atelier calcule avec numpy
    np = None


def faux_fits_couleur(chemin, image16):
    """Écrit une vraie image FITS 16 bits (3, hauteur, largeur), lignes de bas en haut."""
    _, h, w = image16.shape
    cartes = ["SIMPLE  =                    T", "BITPIX  =                   16",
              "NAXIS   =                    3", f"NAXIS1  = {w:20d}", f"NAXIS2  = {h:20d}",
              "NAXIS3  =                    3", "BZERO   =                32768",
              "BSCALE  =                    1", "END"]
    entete = "".join(c.ljust(80) for c in cartes).ljust(2880).encode("ascii")
    donnees = (image16.astype(np.int32) - 32768).astype(">i2").tobytes()
    chemin.write_bytes(entete + donnees + b"\0" * (-len(donnees) % 2880))


class Atelier(Base):
    def atelier(self, fmt="png", **curseurs):
        t = self.travail()
        c = M.Curseurs(**curseurs)
        t.finition_seule = True
        t.atelier = {"base": t.plan.travail / "base_ville_etoiles.fit", "curseurs": c, "format": fmt,
                     "nombres": M.nombres_atelier((0.1, 0.01), c)}
        return t

    def commandes(self, t):
        return [mots for e in M.programme_finition(t) for mots in (e.commandes or e.calcul(4000, 3000))]

    def test_curseurs_relus_bornes(self):
        c = M.Curseurs.depuis({"lumiere": 999, "noir": "x", "cadre": 10, "vert": 0, "inconnu": 3})
        self.assertEqual((c.lumiere, c.noir, c.cadre, c.vert), (40, 55, 25, False))

    def test_curseurs_gardes_par_cible(self):
        t = self.travail()
        t.plan.travail.mkdir(parents=True)
        M.garder_curseurs(t.plan, M.Curseurs(noir=80, vert=False))
        relu = M.lire_curseurs(t.plan)
        self.assertEqual((relu.noir, relu.vert), (80, False))

    def test_programme_par_defaut(self):
        noms = [m[0] for m in self.commandes(self.atelier())]
        self.assertEqual(noms, ["cd", "load", "rmgreen", "save", "load", "mtf", "mtf",
                                "denoise", "satu", "savepng", "cd", "close"])

    def test_programme_suit_les_curseurs(self):
        t = self.atelier("jpg", cadre=50, vert=False, noir=0, contraste=0, saturation=0, bruit=0)
        cmds = self.commandes(t)
        self.assertEqual([m[0] for m in cmds], ["cd", "load", "crop", "mtf", "savejpg", "cd", "close"])
        self.assertEqual(cmds[2], ["crop", "1000", "750", "2000", "1500"])
        self.assertEqual(cmds[4][-1], "100")                       # qualité maximale
        self.assertTrue(cmds[4][1].endswith('M81_atelier"'))

    def test_image_de_depart(self):
        t = self.travail()
        self.assertEqual(M.image_de_depart(t), (None, False))       # rien d'empilé
        (t.plan.nuit / "M81.fit").write_bytes(b"x")
        self.assertEqual(M.image_de_depart(t), (t.plan.nuit / "M81.fit", False))
        t.plan.travail.mkdir(parents=True)
        (t.plan.travail / "base_simple_aucune.fit").write_bytes(b"x")
        self.assertEqual(M.image_de_depart(t), (t.plan.travail / "base_simple_aucune.fit", True))
        (t.plan.travail / "base_ville_etoiles.fit").write_bytes(b"x")   # celle des choix affichés
        self.assertEqual(M.image_de_depart(t)[0].name, "base_ville_etoiles.fit")

    @unittest.skipIf(np is None, "numpy absent")
    def test_lecture_fits_et_reduction(self):
        image = np.zeros((3, 40, 60), dtype=np.uint16)
        image[0, 0, :] = 65535                # rouge sur la première ligne du fichier = le BAS de l'image
        f = self.racine / "essai.fit"
        faux_fits_couleur(f, image)
        lue = M.lire_image_fits(f)
        self.assertEqual(lue.shape, (3, 40, 60))
        self.assertAlmostEqual(float(lue[0, -1, 5]), 1.0, places=4)
        self.assertEqual(float(lue[0, 0, 5]), 0.0)
        self.assertEqual(M.reduire(lue, 1.0, cote_max=30).shape, (20, 30, 3))
        self.assertEqual(M.reduire(lue, 0.5).shape, (20, 30, 3))    # la moitié centrale, sans réduction

    @unittest.skipIf(np is None, "numpy absent")
    def test_etirement_amene_le_fond_a_la_cible(self):
        hasard = np.random.default_rng(1)
        ciel = (0.1 + 0.004 * hasard.standard_normal((200, 300, 3))).astype(np.float32)
        c = M.Curseurs(lumiere=20, noir=0, contraste=0, saturation=0)
        rendu = M.rendu_atelier(ciel, M.nombres_atelier(M.mesurer_fond(ciel), c))
        self.assertAlmostEqual(float(np.median(rendu)), 0.20, delta=0.01)
        # noir à 100 % : le fond de ciel médian tombe à zéro
        c.noir = 100
        rendu = M.rendu_atelier(ciel, M.nombres_atelier(M.mesurer_fond(ciel), c))
        self.assertLess(float(np.median(rendu)), 0.01)

    @unittest.skipIf(np is None, "numpy absent")
    def test_saturation_garde_la_clarte(self):
        pixel = np.array([[[0.6, 0.4, 0.2]]], dtype=np.float32)
        vif = M._plus_vif(pixel, 0.5, 0.0)
        np.testing.assert_allclose(vif[0, 0], [0.7, 0.4, 0.1], atol=1e-6)   # écart ×1,5 autour de 0,4
        np.testing.assert_allclose(M._plus_vif(pixel, 0.5, 0.9), pixel)      # sous le seuil : intact
        self.assertLessEqual(float(M._plus_vif(pixel, 50, 0.0).max()), 0.8 + 1e-6)   # saturation plafonnée

    @unittest.skipIf(np is None, "numpy absent")
    def test_vert_retire(self):
        pixel = np.array([[[0.2, 0.9, 0.4]]], dtype=np.float32)
        np.testing.assert_allclose(M._sans_vert(pixel)[0, 0], [0.2, 0.3, 0.4], atol=1e-6)


if __name__ == "__main__":
    unittest.main(verbosity=1)
