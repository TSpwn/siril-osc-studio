#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
OSC Studio — mini-app de traitement Siril 1.4 (sirilpy + PyQt6)
===============================================================

Petite application « tout-en-un » pour caméra couleur (OSC), pensée pour
débuter facilement — et pour s'enchaîner avec le plugin N.I.N.A. « Mode
Débutant » : on lui donne LE DOSSIER DE LA NUIT tel que N.I.N.A. l'a écrit,
elle se débrouille avec ce qu'elle y trouve.

  1. On choisit le TYPE DE CIBLE (pipeline) :
        - Couleur (large bande)
        - Nébuleuse (bande étroite, filtre dual-band -> composite HOO)
  2. On choisit le DOSSIER DE LA NUIT, par ex. `Astro/2026-09-23`, qui contient
     ce que N.I.N.A. a produit : LIGHT/, et selon la nuit DARK/, FLAT/, BIAS/,
     DARKFLAT/. (Les anciens noms lights/darks/flats/biases marchent aussi.)
  3. L'app lit l'en-tête FITS de chaque photo et affiche les CIBLES trouvées
     (N.I.N.A. range toutes les cibles d'une nuit dans le même LIGHT/ : c'est
     le mot-clé OBJECT qui les sépare). On coche, on lance.

Ce qui n'est pas là n'est PAS bloquant — l'app adapte la calibration :
  * pas de darks  -> darks de la BIBLIOTHÈQUE si un master correspond (même
                     pose, gain, offset, température), sinon sans darks ;
  * pas de flats  -> pas de correction du vignettage (le retrait du gradient
                     en rattrape une partie) ;
  * flats sans bias -> bias SYNTHÉTIQUE (niveau de noir calculé à partir de
                     l'OFFSET écrit par N.I.N.A.), pour les caméras connues.
Chaque master dark fabriqué est rangé dans la bibliothèque, à côté des nuits
(`Astro/_Bibliotheque_Darks/`) : des darks faits UNE fois servent ensuite à
toutes les nuits aux mêmes réglages.

Sorties, dans le dossier de la nuit, une série par cible :
  * <Cible>.fit            -> empilement linéaire brut (à retraiter à la main)
  * <Cible>_processed.tif  -> TIFF 16-bit traité
  * <Cible>_preview.jpg    -> aperçu
Le travail intermédiaire se fait dans `<nuit>/_OSC_Studio/<Cible>/` (liens vers
tes fichiers d'origine, jamais modifiés ni déplacés).

Deux temps (version 0.4.0) :
  * l'EMPILEMENT, long, fait une fois : tri des photos les moins nettes,
    alignement, recadrage sur la zone commune -> <Cible>.fit ;
  * la FINITION, rapide, refaisable à volonté avec d'autres choix : fond de
    ciel, couleurs, cadrage final, vert, étirement, bruit, saturation. Si
    l'empilement existe déjà avec les mêmes photos et les mêmes choix, l'app ne
    refait QUE la finition.

Architecture (volontairement extensible) :
  * le « moteur » (lecture des en-têtes, inventaire, plan, programme Siril,
    exécution) ne dépend ni de Qt ni de Siril : il se teste seul
    (`python tests/test_moteur.py`) ;
  * un type de cible = un objet Pipeline ; un choix offert à l'utilisateur = un
    objet Reglage (l'interface fabrique un menu par Reglage, sans les connaître).

Portabilité macOS / Windows : pathlib partout, chemins transmis à Siril en
notation POSIX entre guillemets, liens physiques (repli : copie).
"""

from dataclasses import dataclass, field
from pathlib import Path
import json
import os
import re
import shutil
import sys

# Réglages mémorisés entre deux lancements. Dans le dossier personnel (et non
# dans le dépôt) pour ne pas le polluer ; chemin construit via pathlib.
SETTINGS_PATH = Path.home() / ".osc_studio_settings.json"


# =============================================================================
#  LA LANGUE (français ou anglais)
# =============================================================================
#
# Tout le programme est écrit en français. Chaque texte montré à l'écran passe
# par tr() : en français elle le rend tel quel ; en anglais elle cherche sa
# traduction dans le dictionnaire ANGLAIS (la clé est le texte français).
# Un texte oublié dans le dictionnaire reste en français : rien ne casse.
#
# La langue est choisie UNE fois, au lancement (beaucoup de textes sont
# fabriqués dès la lecture de ce fichier) : le bouton de langue de la fenêtre
# enregistre le choix et demande de relancer.

LANGUES = ("fr", "en")


def langue_de_depart():
    """Variable OSC_STUDIO_LANG, sinon le choix enregistré, sinon la langue de l'ordinateur."""
    voulue = os.environ.get("OSC_STUDIO_LANG", "").strip().lower()
    if voulue in LANGUES:
        return voulue
    try:
        voulue = json.loads(SETTINGS_PATH.read_text(encoding="utf-8")).get("langue", "")
        if voulue in LANGUES:
            return voulue
    except Exception:
        pass
    try:
        import locale
        systeme = (locale.getlocale()[0] or "").lower()
        return "fr" if systeme.startswith("fr") else "en"
    except Exception:
        return "fr"


LANGUE = langue_de_depart()


def tr(texte):
    """Le texte dans la langue choisie (voir ANGLAIS plus bas)."""
    if LANGUE == "en":
        return ANGLAIS.get(texte, texte)
    return texte


# Traductions anglaises : le texte français sert de clé (voir tr()).
ANGLAIS = {
    "Noir du ciel":
        "Sky black level",
    "Après l'étirement, le fond du ciel est gris. Ce réglage tire ce gris vers le noir : l'image a plus de contraste, mais trop noir efface les parties les plus faibles de la cible (bras d'une galaxie, voiles d'une nébuleuse).":
        "After the stretch the sky background is grey. This setting pulls that grey towards black: the image gets more contrast, but too black wipes out the faintest parts of the target (galaxy arms, nebula veils).",
    "Laisser gris (rien n'est perdu)":
        "Leave grey (nothing is lost)",
    "Sombre":
        "Dark",
    "Bien noir (plus de contraste)":
        "Deep black (more contrast)",
    "Noir du ciel : non appliqué, le fond est resté gris.":
        "Sky black level: not applied, the background stayed grey.",
    " ({} écartées : pas encore à température)":
        " ({} set aside: not yet at temperature)",
    "Cible sans nom":
        "Unnamed target",
    "Darks : {} de cette nuit (même pose, gain et température) ✓":
        "Darks: {} from this night (same exposure, gain and temperature) ✓",
    "Darks : master de la bibliothèque ✓ ({})":
        "Darks: master from the library ✓ ({})",
    "Darks : ceux de cette nuit ne correspondent pas (pose, gain ou température différents) → sans darks":
        "Darks: this night's darks do not match (different exposure, gain or temperature) → no darks",
    "Darks : aucun → bruit thermique et pixels chauds non corrigés (l'empilement en rejette une partie)":
        "Darks: none → thermal noise and hot pixels not corrected (stacking rejects part of them)",
    "Flats : {} ✓ — bias synthétique ({} × OFFSET)":
        "Flats: {} ✓ — synthetic bias ({} × OFFSET)",
    "Flats : {} trouvés mais IGNORÉS — il faut des BIAS ou des DARKFLAT pour les calibrer avec cette caméra":
        "Flats: {} found but IGNORED — BIAS or DARKFLAT frames are needed to calibrate them with this camera",
    "Flats : {} ✓ (calibrés par {} bias/dark-flats)":
        "Flats: {} ✓ (calibrated with {} bias/dark-flats)",
    "Flats : aucun → vignettage non corrigé (le retrait du gradient en rattrape une partie)":
        "Flats: none → vignetting not corrected (gradient removal makes up for part of it)",
    "Dossier de travail inattendu : {}":
        "Unexpected working folder: {}",
    "Tri des photos":
        "Frame selection",
    "Siril mesure la finesse des étoiles sur chaque photo. Écarter les pires (coup de vent, suivi qui a sauté, voile de nuage) donne des étoiles plus fines.":
        "Siril measures star sharpness on every frame. Dropping the worst ones (gust of wind, tracking jump, passing cloud) gives tighter stars.",
    "Garder toutes les photos":
        "Keep every frame",
    "Écarter les 10 % les moins nettes":
        "Drop the 10% least sharp",
    "Écarter les 20 % les moins nettes":
        "Drop the 20% least sharp",
    "Écarter les 30 % les moins nettes":
        "Drop the 30% least sharp",
    "Bords de l'image":
        "Image edges",
    "Le ciel glisse un peu d'une photo à l'autre : les bords ne sont couverts que par une partie des photos et sortent bruités. Recadrer ne garde que la zone vue par toutes les photos.":
        "The sky drifts a little from one frame to the next: the edges are covered by only some of the frames and come out noisy. Cropping keeps only the area seen by every frame.",
    "Recadrer sur la zone commune (bords propres)":
        "Crop to the common area (clean edges)",
    "Garder tout le cadre (bords bruités)":
        "Keep the whole frame (noisy edges)",
    "Fond de ciel":
        "Sky background",
    "La pollution lumineuse éclaire le fond de façon inégale (un côté plus clair que l'autre). Ce filtre modélise ce voile et le soustrait.":
        "Light pollution lights the background unevenly (one side brighter than the other). This filter models that glow and subtracts it.",
    "Ne pas y toucher":
        "Leave it alone",
    "Retrait simple (dégradé régulier, ciel de campagne)":
        "Simple removal (smooth gradient, rural sky)",
    "Ciel de ville (voile fort et irrégulier)":
        "City sky (strong, uneven glow)",
    "Très fort (peut effacer une grande nébuleuse)":
        "Very strong (may erase a large nebula)",
    "Couleurs":
        "Colours",
    "Siril reconnaît les étoiles de la photo dans un catalogue et règle les couleurs pour qu'elles aient leur vraie teinte. Il faut Internet.":
        "Siril matches the stars of the image against a catalogue and sets the colours so they get their true tint. Needs Internet.",
    "Calibrées sur les étoiles (Internet)":
        "Calibrated on the stars (Internet)",
    "Ne pas calibrer":
        "Do not calibrate",
    "Dominante verte":
        "Green cast",
    "Un capteur couleur a deux fois plus de pixels verts : il reste souvent un voile vert, alors que presque rien n'est vert dans le ciel profond.":
        "A colour sensor has twice as many green pixels: a green cast often remains, although almost nothing is green in the deep sky.",
    "Laisser":
        "Keep",
    "Retirer":
        "Remove",
    "Cadrage final":
        "Final framing",
    "Avec un petit objectif, une galaxie n'occupe qu'un timbre-poste au milieu de l'image. Resserrer autour du centre (là où N.I.N.A. a placé la cible) la montre en plus grand, et coupe les coins, souvent les plus abîmés.":
        "With a short lens a galaxy is only a postage stamp in the middle of the image. Tightening around the centre (where N.I.N.A. put the target) shows it larger and cuts off the corners, often the worst part.",
    "Image entière":
        "Whole image",
    "Un peu resserré (coins coupés)":
        "Slightly tighter (corners cut)",
    "Zoom ×2 sur le centre":
        "2× zoom on the centre",
    "Zoom ×3 sur le centre":
        "3× zoom on the centre",
    "Bruit (grain)":
        "Noise (grain)",
    "Lisse le grain du fond de ciel. Trop fort, il donne un aspect « plastique » et efface les détails fins.":
        "Smooths the grain of the sky background. Too strong, it gives a “plastic” look and wipes out fine detail.",
    "Ne pas débruiter":
        "No denoising",
    "Léger":
        "Light",
    "Fort":
        "Strong",
    "Luminosité (étirement)":
        "Brightness (stretch)",
    "L'image empilée paraît noire : l'étirement éclaircit les zones faibles pour faire sortir la cible. Plus il est fort, plus le fond de ciel et le bruit montent.":
        "The stacked image looks black: stretching brightens the faint areas to bring out the target. The stronger it is, the more the sky background and noise come up.",
    "Aucun (image linéaire, à retraiter ailleurs)":
        "None (linear image, to process elsewhere)",
    "Doux (fond bien noir)":
        "Soft (dark background)",
    "Fort (cibles très faibles)":
        "Strong (very faint targets)",
    "Couleurs plus vives":
        "More vivid colours",
    "Renforce les couleurs de la cible sans toucher au fond de ciel.":
        "Boosts the colours of the target without touching the sky background.",
    "Un peu":
        "A little",
    "Beaucoup":
        "A lot",
    "Couleur — cible large bande":
        "Colour — broadband target",
    "Cible couleur classique (galaxies, amas, nébuleuses sans filtre spécial). Les photos sont converties en couleur, alignées, empilées, puis les couleurs sont calibrées sur les étoiles.":
        "Ordinary colour target (galaxies, clusters, nebulae without a special filter). Frames are converted to colour, aligned, stacked, then colours are calibrated on the stars.",
    "Nébuleuse — filtre dual-band (HOO)":
        "Nebula — dual-band filter (HOO)",
    "Nébuleuse photographiée à travers un filtre dual-band (Ha + OIII). Les deux couleurs du filtre sont séparées, empilées chacune de leur côté, puis recomposées : rouge = Ha, vert et bleu = OIII.":
        "Nebula shot through a dual-band filter (Ha + OIII). The two colours of the filter are split, stacked separately, then recombined: red = Ha, green and blue = OIII.",
    "Préparation":
        "Preparation",
    "Photos : conversion et calibration":
        "Frames: conversion and calibration",
    "Alignement des photos":
        "Aligning the frames",
    "Empilement":
        "Stacking",
    "Séparation Ha / OIII":
        "Ha / OIII split",
    "Alignement et empilement {}":
        "Aligning and stacking {}",
    "Composition HOO":
        "HOO composition",
    "Ouverture de l'image déjà calibrée":
        "Opening the already calibrated image",
    "Ouverture de l'image empilée":
        "Opening the stacked image",
    "Fond de ciel : le retrait a échoué, l'image garde son voile.":
        "Sky background: removal failed, the image keeps its glow.",
    "Couleurs : repérage des étoiles (astrométrie)":
        "Colours: locating the stars (plate solving)",
    "Couleurs NON calibrées : Siril n'a pas reconnu le champ d'étoiles (pas d'Internet, ou trop peu d'étoiles).":
        "Colours NOT calibrated: Siril did not recognise the star field (no Internet, or too few stars).",
    "Couleurs : calibration sur les étoiles":
        "Colours: calibration on the stars",
    "Couleurs NON calibrées : les catalogues d'étoiles n'ont pas répondu (Internet ?).":
        "Colours NOT calibrated: the star catalogues did not answer (Internet?).",
    "Mise de côté de l'image calibrée":
        "Setting the calibrated image aside",
    "Cadrage final : non appliqué, l'image est restée entière.":
        "Final framing: not applied, the image stayed whole.",
    "Dominante verte : filtre non appliqué.":
        "Green cast: filter not applied.",
    "Étirement":
        "Stretch",
    "Étirement : il a échoué, l'image est restée linéaire (très sombre).":
        "Stretch: it failed, the image stayed linear (very dark).",
    "Débruitage":
        "Denoising",
    "Débruitage : filtre non appliqué.":
        "Denoising: filter not applied.",
    "Couleurs plus vives : filtre non appliqué.":
        "More vivid colours: filter not applied.",
    "Enregistrement de l'image finie":
        "Saving the finished image",
    "# (commande calculée pendant le traitement, d'après la taille de l'image)":
        "# (command computed during processing, from the image size)",
    "Master dark rangé dans la bibliothèque : {}":
        "Master dark stored in the library: {}",
    "⚠ Master dark non rangé dans la bibliothèque : {}":
        "⚠ Master dark not stored in the library: {}",
    "⚠ Signature de l'empilement non écrite : {}":
        "⚠ Stacking signature not written: {}",
    "taille de l'image inconnue":
        "unknown image size",
    "⚠ « {} » a échoué : {}":
        "⚠ “{}” failed: {}",
    "   → rattrapé par : {}":
        "   → recovered by: {}",
    "⚠ secours en échec aussi : {}":
        "⚠ fallback failed too: {}",
    "{} : sauté.":
        "{}: skipped.",
    "pas assez de place sur le disque : il faut environ {} le temps de l'empilement, il reste {}.":
        "not enough disk space: about {} is needed while stacking, {} is left.",
    "Préparation des fichiers":
        "Preparing the files",
    "l'image empilée a disparu : il faut refaire l'empilement.":
        "the stacked image is gone: stacking must be redone.",
    "arrêté":
        "stopped",
    "Siril ne répond plus.":
        "Siril no longer answers.",
    "connexion à Siril perdue":
        "connection to Siril lost",
    "ERREUR sur {} : {}":
        "ERROR on {}: {}",
    "erreur inattendue : {}":
        "unexpected error: {}",
    "💡  Passe la souris sur un réglage pour savoir à quoi il sert.":
        "💡  Hover over a setting to see what it does.",
    "{} min au total":
        "{} min in total",
    "Darks de la nuit ✓":
        "Night darks ✓",
    "Darks bibliothèque ✓":
        "Library darks ✓",
    "Sans darks":
        "No darks",
    "Sans flats":
        "No flats",
    "Couleurs : {}":
        "Colours: {}",
    "{} écartées (refroidissement)":
        "{} set aside (cooling)",
    "Déjà empilée → finition seule":
        "Already stacked → finishing only",
    "De la nuit N.I.N.A. à l'image finie — Siril 1.4":
        "From the N.I.N.A. night to the finished image — Siril 1.4",
    "Aide":
        "Help",
    "La nuit":
        "The night",
    "📅  Dernière nuit":
        "📅  Latest night",
    "Le dossier daté le plus récent, à côté de celui-ci":
        "The most recent dated folder, next to this one",
    "Le dossier daté écrit par N.I.N.A. — ex. Astro/2026-09-23":
        "The dated folder written by N.I.N.A. — e.g. Astro/2026-09-23",
    "Parcourir…":
        "Browse…",
    "Les cibles de la nuit":
        "Targets of the night",
    "Écarter les photos prises pendant le refroidissement":
        "Set aside the frames taken while the camera was cooling",
    "Long (plusieurs minutes), mais à faire une seule fois : il additionne tes photos.":
        "Slow (several minutes), but done only once: it adds your frames together.",
    "Type de cible":
        "Target type",
    "Tout réempiler, même si l'empilement est déjà fait":
        "Stack everything again, even if stacking is already done",
    "Supprimer les fichiers intermédiaires à la fin (des dizaines de Go)":
        "Delete intermediate files at the end (tens of GB)",
    "La finition":
        "Finishing",
    "Rapide (quelques secondes) : change un choix, relance, compare — autant de fois que tu veux, sans réempiler.":
        "Fast (a few seconds): change a choice, run again, compare — as often as you like, without stacking again.",
    "🚀   Lancer le traitement":
        "🚀   Start processing",
    "Arrêter":
        "Stop",
    "✨  Résultat":
        "✨  Result",
    "Ouvrir l'image":
        "Open the image",
    "Ouvrir le dossier":
        "Open the folder",
    "▸  Journal détaillé":
        "▸  Detailed log",
    "  Journal détaillé":
        "  Detailed log",
    "Choisir le dossier de la nuit":
        "Choose the night folder",
    "Aucune nuit":
        "No night",
    "Aucun dossier daté (AAAA-MM-JJ) avec des photos dans :\n{}":
        "No dated folder (YYYY-MM-DD) with frames in:\n{}",
    "Choisis d'abord le dossier de la nuit.":
        "Choose the night folder first.",
    "✗ Dossier introuvable.":
        "✗ Folder not found.",
    "dossier LIGHT vide ou absent":
        "LIGHT folder empty or missing",
    "prêtes":
        "ready",
    "bibliothèque ou sans":
        "library or none",
    "de cette nuit":
        "from this night",
    "vignettage corrigé":
        "vignetting corrected",
    "vignettage non corrigé":
        "vignetting not corrected",
    "pour les flats":
        "for the flats",
    "pas nécessaire":
        "not needed",
    "synthétique si possible":
        "synthetic if possible",
    "📚  Bibliothèque de darks : {} master(s) ":
        "📚  Dark library: {} master(s) ",
    "— se remplit toute seule":
        "— fills up by itself",
    "Aucune photo dans LIGHT.":
        "No frame in LIGHT.",
    "{} série(s) trouvée(s) — une série = même cible, même pose, même gain.":
        "{} series found — one series = same target, same exposure, same gain.",
    "✓  Déjà fait — rien à refaire":
        "✓  Already done — nothing to redo",
    "À faire pour {} série(s) sur {}":
        "To do for {} series out of {}",
    "À faire":
        "To do",
    "✨   Refaire la finition  (quelques secondes)":
        "✨   Redo the finishing  (a few seconds)",
    "🚀   Empiler puis finir  (plusieurs minutes)":
        "🚀   Stack then finish  (several minutes)",
    "  — {} séries":
        "  — {} series",
    "●  Siril connecté":
        "●  Siril connected",
    "●  Siril non connecté":
        "●  Siril not connected",
    "●  Connexion…":
        "●  Connecting…",
    "Connexion impossible":
        "Cannot connect",
    "Impossible de se connecter à Siril :\n{}\n\nLance ce script depuis le menu Scripts > Scripts Python de Siril.":
        "Cannot connect to Siril:\n{}\n\nRun this script from Siril's Scripts > Python Scripts menu.",
    "Traitement en cours…":
        "Processing…",
    "{} : empilement déjà fait → finition seule":
        "{}: stacking already done → finishing only",
    "Arrêt…":
        "Stopping…",
    "Arrêt demandé — fin de la commande en cours…":
        "Stop requested — finishing the current command…",
    "Connexion à Siril perdue.":
        "Connection to Siril lost.",
    "Connexion perdue":
        "Connection lost",
    "Arrêté.":
        "Stopped.",
    "⚠  Terminé avec des erreurs — voir le journal détaillé.":
        "⚠  Finished with errors — see the detailed log.",
    "Erreur de traitement":
        "Processing error",
    "Réussies : ":
        "Succeeded: ",
    "En échec :\n":
        "Failed:\n",
    "un filtre sauté":
        "one filter skipped",
    "⚠  Terminé, avec ":
        "⚠  Finished, with ",
    "{} filtres sautés":
        "{} filters skipped",
    " — voir sous « Résultat ».":
        " — see under “Result”.",
    "✅  Terminé : ":
        "✅  Done: ",
    "(pas d'aperçu)":
        "(no preview)",
    "Empilement + finition":
        "Stacking + finishing",
    "Finition seule":
        "Finishing only",
    "Traitement en cours":
        "Processing",
    "Un traitement est en cours. L'arrêter et fermer la fenêtre ?":
        "Processing is running. Stop it and close the window?",
    "Fermer":
        "Close",
    "L'empilement":
        "Stacking",
    # --- L'atelier (0.6.0)
    "Ouverture de l'image…":
        "Opening the image…",
    "image illisible (format FITS inattendu)":
        "unreadable image (unexpected FITS format)",
    "Ouverture de l'image":
        "Opening the image",
    "🎨  Atelier":
        "🎨  Workshop",
    "Régler la finition avec des curseurs, en voyant l'image changer":
        "Tune the finishing with sliders while watching the image change",
    "Double-clic : revenir à la valeur d'origine":
        "Double-click: back to the original value",
    "Bouge les curseurs : l'image change tout de suite. Rien n'est écrit tant que tu n'enregistres pas.":
        "Move the sliders: the image changes right away. Nothing is written until you save.",
    "👁  Maintenir : avant / après":
        "👁  Hold: before / after",
    "Tant que tu appuies, tu vois l'image avec les réglages d'origine":
        "While you hold it, you see the image with the original settings",
    "Départ":
        "Start",
    "Trois points de départ tout faits : les curseurs s'y placent d'eux-mêmes":
        "Three ready-made starting points: the sliders move there by themselves",
    "Retirer la dominante verte":
        "Remove the green cast",
    "↺  Tout remettre d'origine":
        "↺  Reset everything",
    "💾   Enregistrer":
        "💾   Save",
    "⭐ PNG 16 bits — la meilleure qualité : aucune perte, toutes les nuances. Gros fichier (environ 60 Mo). Conseillé pour garder ton image.":
        "⭐ 16-bit PNG — the best quality: lossless, every shade kept. Large file (about 60 MB). Recommended to keep your image.",
    "JPG qualité maximale — léger (environ 10 Mo), parfait pour envoyer ou publier. Une très légère perte, invisible à l'œil.":
        "JPG at maximum quality — light (about 10 MB), perfect to send or publish. A very slight loss, invisible to the eye.",
    "TIFF 16 bits — sans perte aussi. À choisir si tu veux encore retoucher l'image dans Photoshop, GIMP ou Lightroom.":
        "16-bit TIFF — lossless too. Pick it if you still want to edit the image in Photoshop, GIMP or Lightroom.",
    "AVANT — réglages d'origine":
        "BEFORE — original settings",
    "Enregistrement…":
        "Saving…",
    "Siril refait le travail sur l'image entière…":
        "Siril is redoing the work on the full image…",
    "🎨  Affiner dans l'atelier":
        "🎨  Fine-tune in the workshop",
    "⚠  Cette image n'a pas encore eu son fond de ciel retiré ni ses couleurs calibrées : lance d'abord le traitement une fois, puis reviens ici.":
        "⚠  This image has not had its sky background removed nor its colours calibrated yet: run the processing once first, then come back here.",
    "Naturel":
        "Natural",
    "Contrasté":
        "Punchy",
    "Doux":
        "Soft",
    "Luminosité":
        "Brightness",
    "Fait sortir les parties faibles (l'« étirement »).":
        "Brings out the faint parts (the “stretch”).",
    "Assombrit le fond. Trop fort, il avale les extensions faibles.":
        "Darkens the background. Too strong, it swallows the faint extensions.",
    "Contraste":
        "Contrast",
    "À droite : plus de relief. À gauche : plus doux.":
        "Right: more punch. Left: softer.",
    "Rend les couleurs plus vives, sans colorer le fond.":
        "Makes colours more vivid, without tinting the background.",
    "Cadrage":
        "Framing",
    "Resserre autour du centre de l'image.":
        "Tightens around the centre of the image.",
    "Anti-bruit":
        "Noise reduction",
    "Lisse le grain. Appliqué par Siril à l'enregistrement (pas visible ici).":
        "Smooths the grain. Applied by Siril when saving (not visible here).",
    "Siril est occupé ou déconnecté : réessaie dans un instant.":
        "Siril is busy or disconnected: try again in a moment.",
    "le fichier n'a pas été écrit":
        "the file was not written",
    "Un instant : l'enregistrement se termine…":
        "One moment: the save is finishing…",
    "Atelier":
        "Workshop",
    "Cette série n'est pas encore empilée : lance d'abord le traitement.":
        "This series is not stacked yet: run the processing first.",
    "Atelier — {}":
        "Workshop — {}",
    "🎨  Atelier — {}":
        "🎨  Workshop — {}",
    "Impossible d'ouvrir l'image : {}":
        "Cannot open the image: {}",
    "{} — {} × {} pixels. Rien n'est écrit tant que tu n'enregistres pas.":
        "{} — {} × {} pixels. Nothing is written until you save.",
    "image entière":
        "full image",
    "aucun":
        "none",
    "✅  Image enregistrée — {}":
        "✅  Image saved — {}",
    "❌  L'enregistrement a échoué : {}":
        "❌  Saving failed: {}",
    "✅  Enregistré : {} ({} Mo)":
        "✅  Saved: {} ({} MB)",
    "zoom ×{}":
        "zoom ×{}",
}

VERSION = "0.6.0"

# Dossier de travail créé DANS la nuit, et bibliothèque de darks À CÔTÉ des nuits
DOSSIER_TRAVAIL = "_OSC_Studio"
DOSSIER_BIBLIOTHEQUE = "_Bibliotheque_Darks"


def nom_de_sortie(cible):
    """« M 81 » -> « M81 », « NGC 7000 » -> « NGC7000 » ; sinon sanitize_name."""
    compact = re.sub(r"^([A-Za-z]{1,5})\s+(\d)", r"\1\2", (cible or "").strip())
    return sanitize_name(compact, "Cible")


def sanitize_name(raw, default="result"):
    """Nettoie un nom de sortie pour en faire un nom de fichier sûr et sans espace.

    Sans espace = pas besoin de guillemets, et le découpage des arguments Siril
    reste fiable. Retourne `default` si le résultat est vide.
    """
    raw = (raw or "").strip()
    if not raw:
        return default
    cleaned = re.sub(r"\s+", "_", raw)              # espaces -> underscore
    cleaned = re.sub(r"[^A-Za-z0-9._-]", "", cleaned)  # ne garder que sûr
    cleaned = re.sub(r"_+", "_", cleaned).strip("_.")
    # Exiger au moins un caractère alphanumérique : évite ".."/"." (remontée
    # d'arborescence) et les noms vides après nettoyage.
    if not re.search(r"[A-Za-z0-9]", cleaned):
        return default
    return cleaned


def chemin_siril(p: Path) -> str:
    """Chemin absolu pour une commande Siril : POSIX et entre guillemets
    (sirilpy recolle les arguments avec des espaces)."""
    return '"' + Path(p).resolve().as_posix() + '"'


# =============================================================================
#  LECTURE DES EN-TÊTES FITS (sans astropy : Siril ne l'embarque pas)
# =============================================================================

FITS_EXTS = {".fit", ".fits", ".fts"}

# Extensions comptées comme des images (brutes RAW ou FITS) dans les sous-dossiers.
# Le Canon R8 produit du .CR3 ; N.I.N.A. sauve du .fits.
IMAGE_EXTS = FITS_EXTS | {
    ".cr3", ".cr2", ".nef", ".arw", ".dng",     # RAW (Canon R8 = CR3)
    ".raw", ".pef", ".orf", ".raf",             # autres RAW
    ".tif", ".tiff", ".xisf", ".ser",
}


def _valeur_fits(texte):
    """Valeur d'une carte FITS : chaîne, booléen, entier ou réel."""
    v = texte.strip()
    if v.startswith("'"):
        sortie, i, s = "", 0, v[1:]
        while i < len(s):
            if s[i] == "'":
                if i + 1 < len(s) and s[i + 1] == "'":   # '' = apostrophe
                    sortie += "'"
                    i += 2
                    continue
                break
            sortie += s[i]
            i += 1
        return sortie.rstrip()
    v = v.split("/")[0].strip()
    if v == "T":
        return True
    if v == "F":
        return False
    for conv in (int, float):
        try:
            return conv(v)
        except ValueError:
            pass
    return v


def lire_entete(chemin: Path) -> dict:
    """En-tête principal d'un FITS ({} si illisible ou si ce n'est pas un FITS)."""
    if Path(chemin).suffix.lower() not in FITS_EXTS:
        return {}
    entete = {}
    try:
        with open(chemin, "rb") as f:
            for _ in range(200):                     # 200 blocs = garde-fou
                bloc = f.read(2880)
                if len(bloc) < 2880:
                    break
                for k in range(36):
                    carte = bloc[k * 80:(k + 1) * 80].decode("ascii", "replace")
                    cle = carte[:8].strip()
                    if cle == "END":
                        return entete
                    if carte[8:10] == "= ":
                        entete[cle] = _valeur_fits(carte[10:])
    except OSError:
        pass
    return entete


def _nombre(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


@dataclass
class Photo:
    chemin: Path
    entete: dict = field(default_factory=dict)

    @property
    def pose(self):
        return _nombre(self.entete.get("EXPTIME", self.entete.get("EXPOSURE")))

    @property
    def gain(self):
        return _nombre(self.entete.get("GAIN"))

    @property
    def offset(self):
        return _nombre(self.entete.get("OFFSET"))

    @property
    def binning(self):
        return _nombre(self.entete.get("XBINNING")) or 1

    @property
    def consigne(self):
        return _nombre(self.entete.get("SET-TEMP"))

    @property
    def temperature(self):
        return _nombre(self.entete.get("CCD-TEMP"))

    @property
    def cible(self):
        # N.I.N.A. écrit OBJECT. Le plugin Mode Débutant y mettait « M 81 — Bode's
        # Galaxy », dont le tiret devient « ? » dans le FITS : on garde le nom
        # de catalogue, avant le séparateur.
        nom = str(self.entete.get("OBJECT") or "")
        nom = re.split(r"\s+[?—–-]\s+", nom)[0]
        return re.sub(r"\s+", " ", nom).strip()

    def hors_temperature(self, consigne):
        """Photo prise à plus de 1 °C de la consigne FINALE de sa série.

        ⚠ Pas SET-TEMP de la photo elle-même : pendant la descente, N.I.N.A.
        écrit la consigne INTERMÉDIAIRE de sa rampe (vu le 23 sept 2026 :
        SET-TEMP -7 pour un capteur à -2,7 °C), si bien qu'une photo prise en
        plein refroidissement paraît « à température »."""
        t = self.temperature
        return consigne is not None and t is not None and abs(consigne - t) > 1.0


# =============================================================================
#  INVENTAIRE DU DOSSIER DE LA NUIT
# =============================================================================

# Noms de sous-dossiers reconnus (casse ignorée). Les premiers sont ceux de
# N.I.N.A. ($$IMAGETYPE$$), les suivants ceux des scripts Siril d'origine.
TYPES_DOSSIERS = {
    "lights": ("light", "lights"),
    "darks": ("dark", "darks"),
    "flats": ("flat", "flats"),
    "biases": ("bias", "biases", "offset", "offsets"),
    "darkflats": ("darkflat", "darkflats", "flatdark", "flatdarks", "dark_flat", "flat_dark"),
}

# Caméras dont le niveau de noir est connu : bias = facteur × OFFSET (en ADU
# 16 bits). SV405CC : 1920 ADU mesurés sur des darks à OFFSET 30 (23 sept 2026)
# = 64 × 30. Une caméra absente de cette table ne reçoit PAS de bias
# synthétique : mieux vaut pas de flats qu'un flat mal calibré.
FACTEUR_BIAS_OFFSET = {
    "SV405CC": 64,
}

# Capteur SPCC (base de données Siril) selon la caméra écrite par N.I.N.A.
# (INSTRUME). Inconnue -> `spcc` utilise les réglages de l'outil SPCC.
CAPTEURS_SPCC = {
    "SV405CC": "Sony IMX294",
    "ASI294MC": "Sony IMX294",
    "SV605CC": "Sony IMX533",
    "ASI533MC": "Sony IMX533",
    "ASI2600MC": "Sony IMX571",
    "ASI585MC": "Sony IMX585",
    "ASI662MC": "Sony IMX662",
    "ASI678MC": "Sony IMX678",
    "ASI183MC": "Sony IMX183",
    "ASI071MC": "Sony IMX071",
}


def _cherche_table(table, instrument):
    cle = re.sub(r"[^A-Z0-9]", "", str(instrument or "").upper())
    for modele, valeur in table.items():
        if modele in cle:
            return valeur
    return None


def trouver_sous_dossier(nuit: Path, genre: str):
    """Le sous-dossier d'un genre (lights, darks…), quelle que soit sa casse."""
    try:
        for enfant in nuit.iterdir():
            if enfant.is_dir() and enfant.name.lower() in TYPES_DOSSIERS[genre]:
                return enfant
    except OSError:
        pass
    return None


def lister_images(dossier) -> list:
    """Fichiers image directement dans le dossier (non récursif, comme `convert`)."""
    if dossier is None:
        return []
    try:
        return sorted(f for f in dossier.iterdir()
                      if f.is_file() and f.suffix.lower() in IMAGE_EXTS)
    except OSError:
        return []


@dataclass
class Inventaire:
    nuit: Path
    dossiers: dict      # genre -> Path | None
    photos: dict        # genre -> [Photo]


def inventorier(nuit: Path) -> Inventaire:
    dossiers, photos = {}, {}
    for genre in TYPES_DOSSIERS:
        d = trouver_sous_dossier(nuit, genre)
        dossiers[genre] = d
        photos[genre] = [Photo(f, lire_entete(f)) for f in lister_images(d)]
    return Inventaire(nuit, dossiers, photos)


@dataclass
class Groupe:
    """Une série homogène : même cible, même pose, même gain/offset/binning."""
    cible: str
    pose: object
    gain: object
    offset: object
    binning: object
    photos: list = field(default_factory=list)     # retenues
    ecartees: list = field(default_factory=list)   # hors température
    consigne: object = None                        # consigne finale (la plus fréquente)

    @property
    def reference(self) -> Photo:
        return self.photos[0] if self.photos else self.ecartees[0]

    def resume(self) -> str:
        morceaux = [self.cible or tr("Cible sans nom")]
        if self.pose is not None:
            morceaux.append(f"{self.pose:g} s")
        if self.gain is not None:
            morceaux.append(f"gain {self.gain}")
        if self.consigne is not None:
            morceaux.append(f"{self.consigne:g} °C")
        texte = " · ".join(morceaux) + f" — {len(self.photos)} photos"
        if self.ecartees:
            texte += tr(" ({} écartées : pas encore à température)").format(len(self.ecartees))
        return texte


def consigne_finale(photos: list):
    """La consigne de température la plus fréquente d'une série (la rampe de
    refroidissement ne dure que quelques photos)."""
    compte = {}
    for p in photos:
        if p.consigne is not None:
            compte[round(p.consigne)] = compte.get(round(p.consigne), 0) + 1
    return max(compte, key=compte.get) if compte else None


def grouper(lights: list, ecarter_hors_temperature: bool, nom_defaut: str) -> list:
    """Sépare les photos d'une nuit en séries homogènes."""
    groupes = {}
    for p in lights:
        cle = (p.cible or nom_defaut, p.pose, p.gain, p.offset, p.binning)
        if cle not in groupes:
            groupes[cle] = Groupe(*cle)
        groupes[cle].photos.append(p)
    resultat = []
    for g in groupes.values():
        g.consigne = consigne_finale(g.photos)
        if ecarter_hors_temperature:
            toutes = g.photos
            g.photos = [p for p in toutes if not p.hors_temperature(g.consigne)]
            g.ecartees = [p for p in toutes if p.hors_temperature(g.consigne)]
        if not g.photos:
            # Aucune à température (refroidissement jamais atteint) : on garde
            # tout plutôt que de ne rien traiter.
            g.photos, g.ecartees = g.ecartees, []
        resultat.append(g)
    return sorted(resultat, key=lambda g: -len(g.photos))


def _egal(a, b, tolerance=0.0):
    """Égal, ou inconnu d'un côté (on ne rejette pas sur une info absente)."""
    if a is None or b is None:
        return True
    return abs(a - b) <= tolerance


def darks_assortis(groupe: Groupe, darks: list) -> list:
    """Les darks faits aux mêmes réglages que la série (et à température)."""
    return [d for d in darks
            if _egal(d.pose, groupe.pose, 0.5)
            and _egal(d.gain, groupe.gain)
            and _egal(d.offset, groupe.offset)
            and _egal(d.binning, groupe.binning)
            and _egal(d.temperature, groupe.consigne, 1.0)]


def nom_master_dark(groupe: Groupe) -> str:
    morceaux = ["MasterDark"]
    if groupe.pose is not None:
        morceaux.append(f"{groupe.pose:g}s")
    if groupe.gain is not None:
        morceaux.append(f"g{groupe.gain}")
    if groupe.offset is not None:
        morceaux.append(f"o{groupe.offset}")
    if groupe.binning and groupe.binning != 1:
        morceaux.append(f"bin{groupe.binning}")
    if groupe.consigne is not None:
        morceaux.append(f"{groupe.consigne:g}C")
    return "_".join(morceaux) + ".fit"


def bibliotheque(nuit: Path) -> Path:
    return nuit.parent / DOSSIER_BIBLIOTHEQUE


# =============================================================================
#  PLAN DE TRAITEMENT D'UNE SÉRIE
# =============================================================================

@dataclass
class Plan:
    groupe: Groupe
    nuit: Path
    nom: str                    # nom des fichiers de sortie
    darks: list                 # darks de la nuit, assortis
    dark_biblio: object         # Path d'un master de la bibliothèque, ou None
    flats: list
    biais_flats: list           # bias (ou dark-flats) pour calibrer les flats
    biais_synthetique: object   # "=64*$OFFSET" ou None
    capteur_spcc: object        # "Sony IMX294" ou None
    notes: list = field(default_factory=list)   # explications pour l'utilisateur

    @property
    def travail(self) -> Path:
        return self.nuit / DOSSIER_TRAVAIL / self.nom

    @property
    def avec_dark(self):
        return bool(self.darks) or self.dark_biblio is not None

    @property
    def avec_flat(self):
        return bool(self.flats) and (bool(self.biais_flats) or self.biais_synthetique is not None)


def preparer_plan(inv: Inventaire, groupe: Groupe, noms_pris: set) -> Plan:
    ref = groupe.reference
    instrument = ref.entete.get("INSTRUME", "")

    nom = nom_de_sortie(groupe.cible)
    if nom in noms_pris:                     # même cible, autre pose / autre gain
        nom = sanitize_name(f"{nom}_{groupe.pose:g}s" if groupe.pose is not None else nom + "_2")
    while nom in noms_pris:
        nom += "_bis"
    noms_pris.add(nom)

    notes = []

    # -- Darks : ceux de la nuit, sinon la bibliothèque, sinon rien --
    darks = darks_assortis(groupe, inv.photos["darks"])
    dark_biblio = None
    if darks:
        notes.append(tr("Darks : {} de cette nuit (même pose, gain et température) ✓").format(len(darks)))
    else:
        candidat = bibliotheque(inv.nuit) / nom_master_dark(groupe)
        if candidat.is_file():
            dark_biblio = candidat
            notes.append(tr("Darks : master de la bibliothèque ✓ ({})").format(candidat.name))
        elif inv.photos["darks"]:
            notes.append(tr("Darks : ceux de cette nuit ne correspondent pas (pose, gain ou "
                         "température différents) → sans darks"))
        else:
            notes.append(tr("Darks : aucun → bruit thermique et pixels chauds non corrigés "
                         "(l'empilement en rejette une partie)"))

    # -- Flats, et de quoi les calibrer --
    flats = [f for f in inv.photos["flats"] if _egal(f.binning, groupe.binning)]
    biais = inv.photos["biases"] or inv.photos["darkflats"]
    synthetique = None
    if flats and not biais:
        facteur = _cherche_table(FACTEUR_BIAS_OFFSET, instrument)
        if facteur is not None and ref.offset is not None:
            synthetique = f"={facteur}*$OFFSET"
            notes.append(tr("Flats : {} ✓ — bias synthétique ({} × OFFSET)").format(len(flats), facteur))
        else:
            notes.append(tr("Flats : {} trouvés mais IGNORÉS — il faut des BIAS ou des DARKFLAT pour les calibrer avec cette caméra").format(len(flats)))
    elif flats:
        notes.append(tr("Flats : {} ✓ (calibrés par {} bias/dark-flats)").format(len(flats), len(biais)))
    else:
        notes.append(tr("Flats : aucun → vignettage non corrigé (le retrait du gradient en "
                     "rattrape une partie)"))

    plan = Plan(groupe, inv.nuit, nom, darks, dark_biblio, flats, biais, synthetique,
                _cherche_table(CAPTEURS_SPCC, instrument), notes)
    if not plan.avec_flat:
        plan.flats = []
    return plan


def materialiser(plan: Plan):
    """Prépare `<nuit>/_OSC_Studio/<nom>/` : un sous-dossier par genre, peuplé de
    LIENS vers les fichiers d'origine (repli : copie). Les originaux ne sont
    jamais touchés ; ce dossier-ci est à nous et repart de zéro à chaque fois."""
    racine = (plan.nuit / DOSSIER_TRAVAIL).resolve()
    travail = plan.travail.resolve()
    if racine not in travail.parents:        # garde-fou avant tout effacement
        raise RuntimeError(tr("Dossier de travail inattendu : {}").format(travail))
    if travail.exists():
        shutil.rmtree(travail)
    for sous, photos in (("lights", plan.groupe.photos), ("darks", plan.darks),
                         ("flats", plan.flats), ("biases", plan.biais_flats if plan.flats else [])):
        if not photos:
            continue
        cible = travail / sous
        cible.mkdir(parents=True, exist_ok=True)
        for p in photos:
            dest = cible / p.chemin.name
            try:
                os.link(p.chemin, dest)
            except OSError:
                shutil.copy2(p.chemin, dest)


# =============================================================================
#  LES CHOIX : COMMENT EMPILER, COMMENT FINIR
# =============================================================================
#
# Le traitement se fait en DEUX TEMPS, et c'est voulu :
#
#   1. L'EMPILEMENT (long : plusieurs minutes). Il calibre, aligne et additionne
#      les photos. Il produit `<Cible>.fit`, l'image « linéaire » : toute
#      l'information de la nuit y est, mais elle paraît presque noire tant
#      qu'on ne l'a pas étirée.
#   2. La FINITION (rapide : une minute ou deux). Elle part TOUJOURS de
#      `<Cible>.fit` et lui applique les filtres choisis, dans un ordre fixe :
#      fond de ciel -> couleurs -> cadrage -> vert -> étirement -> bruit ->
#      saturation.
#
# Comme la finition ne modifie jamais `<Cible>.fit`, on peut la refaire autant
# de fois qu'on veut avec d'autres choix sans réempiler : c'est ce qui permet
# d'ESSAYER les filtres au lieu de deviner.
#
# Raccourci dans la finition : l'image « fond retiré + couleurs calibrées » est
# mise de côté dans le dossier de travail (`base_….fit`). Tant qu'on ne change
# ni le choix du fond de ciel ni celui des couleurs, les finitions suivantes
# repartent de là : plus besoin d'Internet, et quelques secondes au lieu d'une
# minute. (Et le serveur du catalogue d'étoiles refuse de répondre quand on
# l'interroge trop souvent — vu le 4 déc 2026 après une quinzaine d'essais.)

@dataclass
class Choix:
    """Une valeur possible d'un réglage (une ligne de son menu déroulant)."""
    cle: str
    libelle: str


@dataclass
class Reglage:
    """Un réglage à choix : un menu déroulant dans l'interface.

    L'interface ne connaît PAS la liste des réglages : elle fabrique un menu par
    objet Reglage. Ajouter un filtre = l'ajouter ici, puis dire dans
    `programme_finition` quelles commandes Siril il déclenche."""
    cle: str
    libelle: str
    aide: str            # une phrase pour débutant : à quoi ça sert
    choix: list
    defaut: str

    def valide(self, valeur):
        """La valeur si elle existe encore, sinon le choix par défaut (un vieux
        fichier de réglages ne doit jamais faire planter un traitement)."""
        return valeur if any(c.cle == valeur for c in self.choix) else self.defaut

    def libelle_de(self, valeur):
        return next((c.libelle for c in self.choix if c.cle == valeur), valeur)


# ---- Empilement --------------------------------------------------------------

TRI = Reglage(
    "tri", tr("Tri des photos"),
    tr("Siril mesure la finesse des étoiles sur chaque photo. Écarter les pires "
    "(coup de vent, suivi qui a sauté, voile de nuage) donne des étoiles plus fines."),
    [Choix("toutes", tr("Garder toutes les photos")),
     Choix("90", tr("Écarter les 10 % les moins nettes")),
     Choix("80", tr("Écarter les 20 % les moins nettes")),
     Choix("70", tr("Écarter les 30 % les moins nettes"))],
    "90")

CADRAGE = Reglage(
    "cadrage", tr("Bords de l'image"),
    tr("Le ciel glisse un peu d'une photo à l'autre : les bords ne sont couverts que "
    "par une partie des photos et sortent bruités. Recadrer ne garde que la zone "
    "vue par toutes les photos."),
    [Choix("commun", tr("Recadrer sur la zone commune (bords propres)")),
     Choix("entier", tr("Garder tout le cadre (bords bruités)"))],
    "commun")

# ---- Finition ------------------------------------------------------------------


def _gradient(defaut):
    return Reglage(
        "gradient", tr("Fond de ciel"),
        tr("La pollution lumineuse éclaire le fond de façon inégale (un côté plus clair "
        "que l'autre). Ce filtre modélise ce voile et le soustrait."),
        [Choix("aucun", tr("Ne pas y toucher")),
         Choix("simple", tr("Retrait simple (dégradé régulier, ciel de campagne)")),
         Choix("ville", tr("Ciel de ville (voile fort et irrégulier)")),
         Choix("fort", tr("Très fort (peut effacer une grande nébuleuse)"))],
        defaut)


COULEURS = Reglage(
    "couleurs", tr("Couleurs"),
    tr("Siril reconnaît les étoiles de la photo dans un catalogue et règle les couleurs "
    "pour qu'elles aient leur vraie teinte. Il faut Internet."),
    [Choix("etoiles", tr("Calibrées sur les étoiles (Internet)")),
     Choix("aucune", tr("Ne pas calibrer"))],
    "etoiles")

VERT = Reglage(
    "vert", tr("Dominante verte"),
    tr("Un capteur couleur a deux fois plus de pixels verts : il reste souvent un voile "
    "vert, alors que presque rien n'est vert dans le ciel profond."),
    [Choix("non", tr("Laisser")),
     Choix("oui", tr("Retirer"))],
    "oui")

ZOOM = Reglage(
    "zoom", tr("Cadrage final"),
    tr("Avec un petit objectif, une galaxie n'occupe qu'un timbre-poste au milieu de "
    "l'image. Resserrer autour du centre (là où N.I.N.A. a placé la cible) la montre "
    "en plus grand, et coupe les coins, souvent les plus abîmés."),
    [Choix("entier", tr("Image entière")),
     Choix("75", tr("Un peu resserré (coins coupés)")),
     Choix("50", tr("Zoom ×2 sur le centre")),
     Choix("33", tr("Zoom ×3 sur le centre"))],
    "entier")

BRUIT = Reglage(
    "bruit", tr("Bruit (grain)"),
    tr("Lisse le grain du fond de ciel. Trop fort, il donne un aspect « plastique » et "
    "efface les détails fins."),
    [Choix("aucun", tr("Ne pas débruiter")),
     Choix("leger", tr("Léger")),
     Choix("fort", tr("Fort"))],
    "leger")

ETIREMENT = Reglage(
    "etirement", tr("Luminosité (étirement)"),
    tr("L'image empilée paraît noire : l'étirement éclaircit les zones faibles pour "
    "faire sortir la cible. Plus il est fort, plus le fond de ciel et le bruit montent."),
    [Choix("aucun", tr("Aucun (image linéaire, à retraiter ailleurs)")),
     Choix("doux", tr("Doux (fond bien noir)")),
     Choix("normal", "Normal"),
     Choix("fort", tr("Fort (cibles très faibles)"))],
    "normal")

NOIR = Reglage(
    "noir", tr("Noir du ciel"),
    tr("Après l'étirement, le fond du ciel est gris. Ce réglage tire ce gris vers le "
       "noir : l'image a plus de contraste, mais trop noir efface les parties les plus "
       "faibles de la cible (bras d'une galaxie, voiles d'une nébuleuse)."),
    [Choix("gris", tr("Laisser gris (rien n'est perdu)")),
     Choix("sombre", tr("Sombre")),
     Choix("noir", tr("Bien noir (plus de contraste)"))],
    "sombre")

SATURATION = Reglage(
    "saturation", tr("Couleurs plus vives"),
    tr("Renforce les couleurs de la cible sans toucher au fond de ciel."),
    [Choix("aucune", "Non"),
     Choix("legere", tr("Un peu")),
     Choix("forte", tr("Beaucoup"))],
    "legere")

# Paramètres Siril derrière chaque choix (regroupés ici pour les retoucher sans
# chercher dans le code).
#
# Fond de ciel. `subsky 1` retire un simple plan incliné. `subsky -rbf` pose une
# grille de points de mesure sur le fond et tend une surface souple entre eux :
#   -samples   : points de mesure par ligne ;
#   -tolerance : un point plus clair que (médiane + tolérance × écart) est jugé
#                « pas du fond » et ignoré. ⚠ Avec la valeur d'origine (1.0), tout
#                le côté clair d'un voile de ville était ignoré — donc PAS retiré :
#                mesuré le 4 déc 2026 sur M81 (fond du simple au triple d'un coin
#                à l'autre), le fond restait inégal de 30 fois le bruit ; avec 5.0
#                il tombe à 3 fois.
#   -smooth    : souplesse de la surface (petit = elle suit les détails du voile,
#                mais risque d'avaler une nébuleuse étendue).
FONDS = {
    "simple": ["subsky", "1"],
    "ville": ["subsky", "-rbf", "-samples=25", "-tolerance=5.0", "-smooth=0.3"],
    "fort": ["subsky", "-rbf", "-samples=25", "-tolerance=5.0", "-smooth=0.1"],
}
# autostretch -linked <coupure des ombres en sigmas> <niveau du fond, 0 à 1>
ETIREMENTS = {"doux": ("-2.8", "0.10"), "normal": ("-2.8", "0.16"), "fort": ("-2.8", "0.25")}
# Noir du ciel : part du niveau du fond (celui visé par l'étirement) qui est
# ramenée à zéro par « mtf bas 0.5 1 » (0.5 = simple coupe, sans courbe en plus).
# À 1 le fond médian serait pile noir : la moitié du bruit de fond serait écrêtée.
NOIRS = {"sombre": 0.55, "noir": 0.85}
# denoise -mod=<part de l'image débruitée dans le résultat, 0 à 1>
# ⚠ Toujours APRÈS l'étirement. Essayé le 4 déc 2026 sur M81 : sur l'image
# linéaire, `denoise` ne lissait presque rien et semait des carrés noirs autour
# des étoiles ; après l'étirement, il est propre et efficace.
DEBRUITAGES = {"leger": "0.5", "fort": "1"}
# satu <quantité> <seuil : 1 = ne touche pas au fond de ciel>
SATURATIONS = {"legere": "0.25", "forte": "0.5"}


@dataclass
class Pipeline:
    """Un type de cible sélectionnable, avec SES réglages d'empilement et de finition."""
    key: str
    label: str
    description: str
    empilement: list     # [Reglage]
    finition: list       # [Reglage], dans l'ordre où les filtres s'appliquent

    def defauts(self, reglages: list) -> dict:
        return {r.cle: r.defaut for r in reglages}

    def completer(self, valeurs, reglages: list) -> dict:
        """Des choix complets et valides à partir de choix partiels ou périmés."""
        valeurs = valeurs or {}
        return {r.cle: r.valide(valeurs.get(r.cle, r.defaut)) for r in reglages}


PIPELINES = [
    Pipeline(
        "color",
        tr("Couleur — cible large bande"),
        tr("Cible couleur classique (galaxies, amas, nébuleuses sans filtre spécial). "
        "Les photos sont converties en couleur, alignées, empilées, puis les "
        "couleurs sont calibrées sur les étoiles."),
        [TRI, CADRAGE],
        # « Ciel de ville » par défaut : voir FONDS (essais du 4 déc 2026 sur M81).
        [_gradient("ville"), COULEURS, ZOOM, VERT, ETIREMENT, NOIR, BRUIT, SATURATION],
    ),
    Pipeline(
        "nebula",
        tr("Nébuleuse — filtre dual-band (HOO)"),
        tr("Nébuleuse photographiée à travers un filtre dual-band (Ha + OIII). Les deux "
        "couleurs du filtre sont séparées, empilées chacune de leur côté, puis "
        "recomposées : rouge = Ha, vert et bleu = OIII."),
        # Pas de recadrage : Ha et OIII sont alignés séparément et doivent
        # garder exactement la même taille pour être recomposés.
        [TRI],
        # Plan incliné par défaut : il ne risque pas de « manger » une grande
        # nébulosité diffuse, contrairement au modèle RBF.
        [_gradient("simple"), ZOOM, VERT, ETIREMENT, NOIR, BRUIT, SATURATION],
    ),
]


def pipeline_par_cle(cle):
    return next((p for p in PIPELINES if p.key == cle), PIPELINES[0])


@dataclass
class Travail:
    """Une série à traiter, avec SES choix (chaque série peut avoir les siens)."""
    plan: Plan
    pipeline: Pipeline
    empilement: dict              # cle du réglage -> cle du choix
    finition: dict
    finition_seule: bool = False  # l'empilement existe déjà : on ne refait que la finition
    atelier: dict = None          # réglages de l'atelier : remplace alors toute la finition

    def __post_init__(self):
        self.empilement = self.pipeline.completer(self.empilement, self.pipeline.empilement)
        self.finition = self.pipeline.completer(self.finition, self.pipeline.finition)


# =============================================================================
#  PROGRAMME SIRIL
# =============================================================================

@dataclass
class Etape:
    """Un bloc de commandes Siril.

    * fatale   : son échec arrête la série. Sinon on note l'échec, on prévient
                 l'utilisateur avec `si_echec`, et on passe au bloc suivant.
    * secours  : autres commandes à tenter si le bloc (non fatal) échoue.
    * exige    : clé(s) de blocs précédents ; si l'un a échoué, celui-ci est
                 sauté (inutile de calibrer les couleurs sans astrométrie).
    * calcul   : pour un bloc qui dépend de la TAILLE de l'image chargée (connue
                 seulement pendant l'exécution) : fonction (largeur, hauteur) ->
                 commandes. `commandes` reste alors vide."""
    phase: str
    commandes: list      # [[commande, arg, …], …]
    fatale: bool = True
    cle: str = ""
    exige: object = ""       # une clé, ou un tuple de clés
    secours: list = None
    si_echec: str = ""
    calcul: object = None

    @property
    def poids(self):
        return len(self.commandes) or 1


def _coordonnees_cible(ref: Photo):
    """Centre visé, écrit par N.I.N.A. (OBJCTRA/OBJCTDEC), au format Siril.

    Surtout PAS RA/DEC : c'est la position que CROIT la monture, fausse de
    plusieurs degrés quand elle n'est pas synchronisée — alors qu'après le
    centrage de N.I.N.A. la cible est au centre à quelques secondes près."""
    ra = str(ref.entete.get("OBJCTRA") or "").strip()
    dec = str(ref.entete.get("OBJCTDEC") or "").strip()
    if not ra or not dec:
        return None
    return ra.replace(" ", ":") + "," + dec.replace(" ", ":")


def _recadrage_central(largeur, hauteur, part):
    """Commande `crop` qui garde le rectangle central (part = 0,5 -> zoom ×2)."""
    w, h = max(16, int(largeur * part)), max(16, int(hauteur * part))
    return ["crop", str((largeur - w) // 2), str((hauteur - h) // 2), str(w), str(h)]


def _filtre_tri(tri):
    """Option Siril qui ne garde que les N % de photos aux étoiles les plus fines.
    wFWHM = largeur des étoiles pondérée par leur nombre : une photo voilée par
    un nuage (peu d'étoiles) est pénalisée aussi."""
    return [] if tri == "toutes" else [f"-filter-wfwhm={tri}%"]


def programme_empilement(travail: Travail) -> list:
    """Calibration, alignement, empilement -> `<nuit>/<nom>.fit` (linéaire)."""
    plan, pipeline, choix = travail.plan, travail.pipeline, travail.empilement
    E = [Etape(tr("Préparation"), [["cd", chemin_siril(plan.travail)]])]

    biais_flats = None
    if plan.flats:
        if plan.biais_flats:
            E.append(Etape("Master bias", [
                ["cd", "biases"], ["convert", "bias", "-out=../process"], ["cd", "../process"],
                ["stack", "bias", "rej", "3", "3", "-nonorm", "-out=../masters/bias_stacked"],
                ["cd", ".."]]))
            biais_flats = "-bias=../masters/bias_stacked"
        else:
            biais_flats = f'-bias="{plan.biais_synthetique}"'
        E.append(Etape("Master flat", [
            ["cd", "flats"], ["convert", "flat", "-out=../process"], ["cd", "../process"],
            ["calibrate", "flat", biais_flats],
            ["stack", "pp_flat", "rej", "3", "3", "-norm=mul", "-out=../masters/pp_flat_stacked"],
            ["cd", ".."]]))

    dark = None
    if plan.darks:
        E.append(Etape("Master dark", [
            ["cd", "darks"], ["convert", "dark", "-out=../process"], ["cd", "../process"],
            ["stack", "dark", "rej", "3", "3", "-nonorm", "-out=../masters/dark_stacked"],
            ["cd", ".."]]))
        dark = "-dark=../masters/dark_stacked"
    elif plan.dark_biblio is not None:
        dark = '"-dark=' + Path(plan.dark_biblio).resolve().as_posix() + '"'

    couleur = pipeline.key == "color"
    options = []
    if dark:
        options += [dark, "-cc=dark", "-cfa"]
    if plan.flats:
        options += ["-flat=../masters/pp_flat_stacked", "-equalize_cfa"]
        if not dark:
            # Sans dark, c'est le bias qui retire le niveau de noir des photos
            options.append(biais_flats)
    if couleur:
        options.append("-debayer")

    lights = [["cd", "lights"], ["convert", "light", "-out=../process"], ["cd", "../process"]]
    sequence = "light"
    if options:
        lights.append(["calibrate", "light", *options])
        sequence = "pp_light"
    E.append(Etape(tr("Photos : conversion et calibration"), lights))

    tri = _filtre_tri(choix.get("tri", "toutes"))
    sortie = plan.nuit / plan.nom
    if couleur:
        # Alignement en DEUX passes : la première mesure toutes les photos
        # (étoiles, netteté, décalage) et choisit la meilleure comme référence ;
        # la seconde ne recalcule QUE les photos gardées par le tri.
        applique = ["seqapplyreg", sequence, *tri]
        if choix.get("cadrage") == "commun":
            applique.append("-framing=min")
        E.append(Etape(tr("Alignement des photos"), [["register", sequence, "-2pass"], applique]))
        E.append(Etape(tr("Empilement"), [
            ["stack", "r_" + sequence, "rej", "3", "3", "-norm=addscale", "-output_norm",
             "-rgb_equal", "-32b", "-out=result"],
            ["load", "result"], ["mirrorx", "-bottomup"],
            ["save", chemin_siril(sortie)]]))
    else:
        E.append(Etape(tr("Séparation Ha / OIII"), [["seqextract_HaOIII", sequence, "-resample=ha"]]))
        for numero, couche in (("00001", "Ha"), ("00002", "OIII")):
            E.append(Etape(tr("Alignement et empilement {}").format(couche), [
                ["register", f"{couche}_{sequence}"],
                ["stack", f"r_{couche}_{sequence}", "rej", "3", "3", "-norm=addscale",
                 "-output_norm", "-32b", *tri, f"-out=results_{numero}"],
                ["mirrorx_single", f"results_{numero}"]]))
        E.append(Etape(tr("Composition HOO"), [
            ["register", "results", "-transf=shift", "-interp=none"],
            # Renormalisation de l'OIII sur les statistiques du Ha (PixelMath)
            ["pm", "$r_results_00002$*mad($r_results_00001$)/mad($r_results_00002$)"
                   "-mad($r_results_00001$)/mad($r_results_00002$)*median($r_results_00002$)"
                   "+median($r_results_00001$)"],
            ["save", "OIII_renorm"],
            ["rgbcomp", "r_results_00001", "OIII_renorm", "OIII_renorm", "-out=result"],
            ["load", "result"],
            ["save", chemin_siril(sortie)]]))
    return E


def programme_finition(travail: Travail) -> list:
    """Les filtres choisis, appliqués à `<nuit>/<nom>.fit` (jamais modifié)."""
    if travail.atelier:
        return programme_atelier(travail)
    plan, pipeline, choix = travail.plan, travail.pipeline, travail.finition
    couleur = pipeline.key == "color"
    gradient = choix.get("gradient")
    calibrer = couleur and choix.get("couleurs") == "etoiles"
    base = base_existante(travail)
    if base is not None:
        # Déjà fait lors d'une finition précédente, avec les mêmes choix
        E = [Etape(tr("Ouverture de l'image déjà calibrée"), [
            ["cd", chemin_siril(plan.travail)],
            ["load", chemin_siril(base)]])]
    else:
        E = [Etape(tr("Ouverture de l'image empilée"), [
            ["cd", chemin_siril(plan.travail)],
            ["load", chemin_siril(plan.nuit / plan.nom)]])]

        # Tous les filtres sont NON fatals : si l'un échoue, l'image sort quand
        # même (sans lui) et l'utilisateur est prévenu — mieux que tout perdre.
        if gradient in FONDS:
            E.append(Etape(tr("Fond de ciel"), [FONDS[gradient]], fatale=False, cle="fond",
                           si_echec=tr("Fond de ciel : le retrait a échoué, l'image garde son voile.")))

        if calibrer:
            ref = plan.groupe.reference
            resolution = ["platesolve"]
            centre = _coordonnees_cible(ref)
            if centre:
                resolution.append(centre)
            focale, pixel = _nombre(ref.entete.get("FOCALLEN")), _nombre(ref.entete.get("XPIXSZ"))
            if focale:
                resolution.append(f"-focal={focale:g}")
            if pixel:
                resolution.append(f"-pixelsize={pixel:g}")
            E.append(Etape(tr("Couleurs : repérage des étoiles (astrométrie)"), [resolution],
                           fatale=False, cle="astrometrie",
                           si_echec=tr("Couleurs NON calibrées : Siril n'a pas reconnu le champ "
                                    "d'étoiles (pas d'Internet, ou trop peu d'étoiles).")))
            spcc = ["spcc"]
            if plan.capteur_spcc:
                # Siril veut les guillemets AUTOUR de tout l'argument (espace dans le nom)
                spcc.append(f'"-oscsensor={plan.capteur_spcc}"')
            # Secours : `pcc` compare aux couleurs d'un AUTRE catalogue (NOMAD), sur
            # un autre serveur. Moins précis que SPCC, mais bien mieux que rien
            # quand le serveur Gaia ne répond pas.
            E.append(Etape(tr("Couleurs : calibration sur les étoiles"), [spcc], fatale=False,
                           cle="couleurs", exige="astrometrie", secours=[["pcc"]],
                           si_echec=tr("Couleurs NON calibrées : les catalogues d'étoiles n'ont "
                                    "pas répondu (Internet ?).")))

        if gradient in FONDS or calibrer:
            # Mise de côté — seulement si tout ce qui précède a réussi : une image
            # aux couleurs ratées ne doit pas resservir, on retentera la prochaine fois.
            E.append(Etape(tr("Mise de côté de l'image calibrée"),
                           [["save", chemin_siril(plan.travail / nom_base(travail))]],
                           fatale=False, exige=("fond", "astrometrie", "couleurs")))

    zoom = choix.get("zoom", "entier")
    if zoom != "entier":
        # AVANT l'étirement : il se règle sur le fond de ciel de ce qu'on garde,
        # sans être trompé par un coin abîmé qu'on vient de couper. APRÈS les
        # couleurs : la calibration aime avoir beaucoup d'étoiles. Et AVANT
        # `rmgreen` : Siril 1.4.4 refuse `crop` après lui (« filtre avec session
        # de prévisualisation actif »).
        E.append(Etape(tr("Cadrage final"), [], fatale=False,
                       calcul=lambda largeur, hauteur, part=int(zoom) / 100:
                       [_recadrage_central(largeur, hauteur, part)],
                       si_echec=tr("Cadrage final : non appliqué, l'image est restée entière.")))

    if choix.get("vert") == "oui":
        # ⚠ Siril 1.4.4 : après `rmgreen`, l'image reste dans un état bancal
        # (« session de prévisualisation active ») : `crop` est refusé, et
        # `denoise` travaille sur l'image d'AVANT l'étirement — résultat gris et
        # sans étoiles (constaté le 4 déc 2026). Enregistrer puis recharger
        # l'image remet tout d'aplomb.
        tampon = chemin_siril(plan.travail / NOM_TAMPON)
        E.append(Etape(tr("Dominante verte"), [["rmgreen"], ["save", tampon], ["load", tampon]],
                       fatale=False, si_echec=tr("Dominante verte : filtre non appliqué.")))

    etirement = choix.get("etirement")
    etiree = etirement in ETIREMENTS
    if etiree:
        # -linked : les trois couleurs sont étirées ENSEMBLE, sinon l'étirement
        # défait la calibration des couleurs.
        E.append(Etape(tr("Étirement"), [["autostretch", "-linked", *ETIREMENTS[etirement]]],
                       fatale=False, cle="etirement",
                       si_echec=tr("Étirement : il a échoué, l'image est restée linéaire (très sombre).")))

    # Noir du ciel : juste après l'étirement, qui a posé le fond à un niveau connu
    noir = choix.get("noir")
    if noir in NOIRS and etiree:
        bas = float(ETIREMENTS[etirement][1]) * NOIRS[noir]
        E.append(Etape(tr("Noir du ciel"), [["mtf", f"{bas:.3f}", "0.5", "1"]],
                       fatale=False, exige="etirement",
                       si_echec=tr("Noir du ciel : non appliqué, le fond est resté gris.")))

    # Débruitage et saturation : seulement sur une image étirée (voir DEBRUITAGES ;
    # et sur du linéaire, la saturation n'a presque aucun effet visible).
    bruit = choix.get("bruit")
    if bruit in DEBRUITAGES and etiree:
        # -nocosmetic : la chasse aux pixels chauds a déjà été faite à la calibration
        E.append(Etape(tr("Débruitage"), [["denoise", "-nocosmetic", f"-mod={DEBRUITAGES[bruit]}"]],
                       fatale=False, exige="etirement",
                       si_echec=tr("Débruitage : filtre non appliqué.")))

    saturation = choix.get("saturation")
    if saturation in SATURATIONS and etiree:
        E.append(Etape(tr("Couleurs plus vives"), [["satu", SATURATIONS[saturation], "1"]],
                       fatale=False, exige="etirement",
                       si_echec=tr("Couleurs plus vives : filtre non appliqué.")))

    E.append(Etape(tr("Enregistrement de l'image finie"), [
        ["savetif", chemin_siril(plan.nuit / f"{plan.nom}_processed")],
        # Aperçu en JPG : le PNG pleine taille pesait 55 Mo
        ["savejpg", chemin_siril(plan.nuit / f"{plan.nom}_preview"), "85"],
        ["cd", chemin_siril(plan.nuit)],
        ["close"]]))
    return E


def nom_base(travail: Travail) -> str:
    """Nom de l'image « fond retiré + couleurs calibrées » pour ces choix-là."""
    couleurs = travail.finition.get("couleurs", "aucune") if travail.pipeline.key == "color" else "aucune"
    return f"base_{travail.finition.get('gradient', 'aucun')}_{couleurs}"


def base_existante(travail: Travail):
    """Le fichier mis de côté par une finition précédente, s'il peut resservir.

    Jamais quand on réempile : le dossier de travail repart de zéro, et l'image
    empilée ne sera plus la même."""
    if not travail.finition_seule:
        return None
    for ext in (".fit", ".fits", ".fts"):
        f = travail.plan.travail / (nom_base(travail) + ext)
        if f.is_file():
            return f
    return None


def programme(travail: Travail) -> list:
    """Tout le programme d'une série (empilement sauté s'il est déjà fait)."""
    debut = [] if travail.finition_seule else programme_empilement(travail)
    return debut + programme_finition(travail)


def programme_en_ssf(etapes: list) -> str:
    """Le même programme sous forme de script Siril (.ssf) : il est rangé dans le
    dossier de travail à chaque traitement, pour voir — et rejouer à la main dans
    Siril — exactement ce qui a été fait."""
    lignes = ["requires 1.4.0"]
    for e in etapes:
        lignes.append(f"# --- {e.phase}{'' if e.fatale else '  (facultatif)'}")
        if e.calcul is not None:
            lignes.append(tr("# (commande calculée pendant le traitement, d'après la taille de l'image)"))
        lignes += [" ".join(c) for c in e.commandes]
    return "\n".join(lignes) + "\n"


# =============================================================================
#  L'EMPILEMENT EST-IL DÉJÀ FAIT ?
# =============================================================================

NOM_SIGNATURE = "empilement.json"
NOM_TAMPON = "finition_tampon"       # image provisoire pendant la finition
NOM_RECETTE = "dernier_traitement.ssf"


def fichier_lineaire(plan: Plan):
    """L'image empilée de la série si elle existe (Siril choisit l'extension)."""
    for ext in (".fit", ".fits", ".fts"):
        f = plan.nuit / (plan.nom + ext)
        if f.is_file():
            return f
    return None


def signature(travail: Travail) -> dict:
    """Tout ce dont dépend l'image empilée : les fichiers utilisés et les choix
    d'empilement. Si rien de cela n'a changé, réempiler redonnerait la même image."""
    plan = travail.plan

    def fiche(photos):
        liste = []
        for p in photos:
            try:
                liste.append([p.chemin.name, p.chemin.stat().st_size])
            except OSError:
                liste.append([p.chemin.name, -1])
        return liste

    return {
        "version": 1,
        "pipeline": travail.pipeline.key,
        "choix": dict(sorted(travail.empilement.items())),
        "photos": fiche(plan.groupe.photos),
        "darks": fiche(plan.darks),
        "dark_bibliotheque": plan.dark_biblio.name if plan.dark_biblio is not None else "",
        "flats": fiche(plan.flats),
        "bias": fiche(plan.biais_flats) if plan.flats else [],
        "bias_synthetique": (plan.biais_synthetique or "") if plan.flats else "",
    }


def empilement_fait(travail: Travail) -> bool:
    """Vrai si `<Cible>.fit` existe ET a été fabriqué avec exactement les mêmes
    photos et les mêmes choix : on peut alors ne refaire que la finition."""
    if fichier_lineaire(travail.plan) is None:
        return False
    try:
        ancienne = json.loads((travail.plan.travail / NOM_SIGNATURE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return ancienne == signature(travail)


# =============================================================================
#  PLACE SUR LE DISQUE
# =============================================================================

# Pendant l'empilement, Siril écrit chaque photo plusieurs fois (convertie,
# calibrée + mise en couleur, alignée). Mesuré le 4 déc 2026 sur 119 photos de
# 23 Mo : voir FACTEUR_DISQUE. Ces fichiers sont supprimés à la fin.
FACTEUR_DISQUE = {"color": 14.0, "nebula": 8.0}


def place_necessaire(travail: Travail) -> int:
    """Octets à prévoir pour empiler cette série (0 si finition seule)."""
    if travail.finition_seule:
        return 0
    total = 0
    for p in travail.plan.groupe.photos:
        try:
            total += p.chemin.stat().st_size
        except OSError:
            pass
    return int(total * FACTEUR_DISQUE.get(travail.pipeline.key, 8.0))


def place_libre(dossier: Path) -> int:
    try:
        return shutil.disk_usage(dossier).free
    except OSError:
        return -1          # inconnu : on ne bloque pas


def en_go(octets) -> str:
    return f"{octets / 1e9:.0f} Go" if octets >= 10e9 else f"{octets / 1e9:.1f} Go"


# =============================================================================
#  EXÉCUTION (sans Qt : se teste avec siril-cli + pyscript)
# =============================================================================

@dataclass
class Resultat:
    """Ce qu'a donné une série."""
    travail: Travail
    reussi: bool = False
    erreur: str = ""
    avertissements: list = field(default_factory=list)   # filtres sautés, en clair
    duree: float = 0.0

    @property
    def nom(self):
        return self.travail.plan.nom


@dataclass
class Bilan:
    resultats: list = field(default_factory=list)
    arrete: bool = False            # l'utilisateur a demandé l'arrêt
    connexion_perdue: str = ""      # message si Siril ne répond plus

    @property
    def reussis(self):
        return [r for r in self.resultats if r.reussi]

    @property
    def echecs(self):
        return [r for r in self.resultats if not r.reussi]


class ArretDemande(Exception):
    pass


def ressemble_a_une_coupure(erreur) -> bool:
    """Quand Siril plante ou se ferme en plein traitement, sirilpy ne lève pas
    toujours SirilConnectionError : l'erreur parle alors du « pipe » (le tuyau
    par lequel le script lui parle). Vu le 4 déc 2026 : sans ce test, chaque
    filtre suivant était noté « échoué » l'un après l'autre."""
    texte = str(erreur).lower()
    return any(mot in texte for mot in ("pipe", "_send_command", "canal de communication"))


def apres_empilement(travail: Travail, journal):
    """Travail de fichiers une fois `<Cible>.fit` écrit."""
    plan = travail.plan
    # Le master dark de cette nuit rejoint la bibliothèque (s'il n'y est pas)
    if plan.darks:
        masters = plan.travail / "masters"
        for ext in (".fit", ".fits", ".fts"):
            source = masters / ("dark_stacked" + ext)
            if source.is_file():
                dest = bibliotheque(plan.nuit) / nom_master_dark(plan.groupe)
                try:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    if not dest.exists():
                        shutil.copy2(source, dest)
                        journal(tr("Master dark rangé dans la bibliothèque : {}").format(dest.name))
                except OSError as e:
                    journal(tr("⚠ Master dark non rangé dans la bibliothèque : {}").format(e))
                break
    # La signature : c'est elle qui permettra de ne refaire que la finition
    try:
        (plan.travail / NOM_SIGNATURE).write_text(
            json.dumps(signature(travail), indent=1), encoding="utf-8")
    except OSError as e:
        journal(tr("⚠ Signature de l'empilement non écrite : {}").format(e))


def faire_le_menage(plan: Plan, commande):
    """Supprime les fichiers intermédiaires (des dizaines de Go) : les photos
    converties / calibrées / alignées, et nos liens vers les photos d'origine.
    Restent : les masters, la signature, l'image calibrée mise de côté.

    Siril doit d'abord SORTIR du dossier et fermer ce qu'il y a ouvert : sous
    Windows, on ne peut pas supprimer un dossier dans lequel un programme se
    trouve encore (constaté le 4 déc 2026 : `process` restait en place)."""
    for mots in (["close"], ["cd", chemin_siril(plan.nuit)]):
        try:
            commande(*mots)
        except Exception:
            pass
    for sous in ("process", "lights", "darks", "flats", "biases"):
        shutil.rmtree(plan.travail / sous, ignore_errors=True)


def executer(travaux: list, commande, journal=None, phase=None, progres=None,
             arret=None, nettoyer=True, connexion_perdue=(), taille=None) -> Bilan:
    """Traite les séries l'une après l'autre.

    * commande(*mots)     : exécute UNE commande Siril, lève une exception si elle échoue ;
    * journal(texte), phase(texte), progres(fait, total) : pour suivre l'avancement ;
    * arret()             : renvoie True quand l'utilisateur veut arrêter
                            (pris en compte entre deux commandes) ;
    * connexion_perdue    : types d'exception qui veulent dire « Siril ne répond
                            plus » — inutile alors de continuer ;
    * taille()            : (largeur, hauteur) de l'image chargée dans Siril, pour
                            les blocs « calculés » (le cadrage final)."""
    import time
    journal = journal or (lambda _t: None)
    phase = phase or (lambda _t: None)
    progres = progres or (lambda _f, _t: None)
    arret = arret or (lambda: False)

    programmes = [(t, programme_empilement(t) if not t.finition_seule else [],
                   programme_finition(t)) for t in travaux]
    total = sum(e.poids for _, a, b in programmes for e in a + b)
    fait = 0
    bilan = Bilan()
    progres(0, total)

    def lancer(mots):
        if arret():
            raise ArretDemande()
        journal("> " + " ".join(mots))
        commande(*mots)

    def derouler(etapes, tag, resultat):
        """Exécute une suite de blocs ; renvoie le nombre de commandes comptées."""
        nonlocal fait
        rates = set()
        for etape in etapes:
            debut = fait
            phase(tag + etape.phase)
            exige = (etape.exige,) if isinstance(etape.exige, str) else tuple(etape.exige)
            if any(cle and cle in rates for cle in exige):
                rates.add(etape.cle)              # sauté : un prérequis a échoué
            else:
                try:
                    commandes = etape.commandes
                    if etape.calcul is not None:
                        if taille is None:
                            raise RuntimeError(tr("taille de l'image inconnue"))
                        commandes = etape.calcul(*taille())
                    for mots in commandes:
                        lancer(mots)
                        fait += 1
                        progres(fait, total)
                except (ArretDemande, *connexion_perdue):
                    raise
                except Exception as e:
                    if etape.fatale:
                        raise
                    journal(tr("⚠ « {} » a échoué : {}").format(etape.phase, e))
                    rattrape = False
                    if etape.secours:
                        try:
                            for mots in etape.secours:
                                lancer(mots)
                            rattrape = True
                            journal(tr("   → rattrapé par : {}").format(' '.join(etape.secours[-1])))
                        except (ArretDemande, *connexion_perdue):
                            raise
                        except Exception as e2:
                            journal(tr("⚠ secours en échec aussi : {}").format(e2))
                    if not rattrape:
                        rates.add(etape.cle)
                        resultat.avertissements.append(etape.si_echec or tr("{} : sauté.").format(etape.phase))
            fait = debut + etape.poids            # bloc fini, réussi ou sauté
            progres(fait, total)

    for travail, empilement, finition in programmes:
        plan = travail.plan
        tag = f"[{plan.nom}] " if len(programmes) > 1 else ""
        resultat = Resultat(travail)
        bilan.resultats.append(resultat)
        depart = time.time()
        try:
            if empilement:
                besoin, libre = place_necessaire(travail), place_libre(plan.nuit)
                if 0 <= libre < besoin:
                    raise RuntimeError(
                        tr("pas assez de place sur le disque : il faut environ {} le temps de l'empilement, il reste {}.").format(en_go(besoin), en_go(libre)))
                phase(tag + tr("Préparation des fichiers"))
                materialiser(plan)
            elif fichier_lineaire(plan) is None:
                raise RuntimeError(tr("l'image empilée a disparu : il faut refaire l'empilement."))
            try:
                plan.travail.mkdir(parents=True, exist_ok=True)
                (plan.travail / NOM_RECETTE).write_text(
                    programme_en_ssf(empilement + finition), encoding="utf-8")
            except OSError:
                pass
            if empilement:
                derouler(empilement, tag, resultat)
                apres_empilement(travail, journal)
            derouler(finition, tag, resultat)
            resultat.reussi = True
            for tampon in plan.travail.glob(NOM_TAMPON + ".*"):
                try:
                    tampon.unlink()
                except OSError:
                    pass
        except ArretDemande:
            bilan.arrete = True
            resultat.erreur = tr("arrêté")
        except connexion_perdue as e:
            bilan.connexion_perdue = str(e) or tr("Siril ne répond plus.")
            resultat.erreur = tr("connexion à Siril perdue")
        except Exception as e:
            resultat.erreur = str(e)
            journal(tr("ERREUR sur {} : {}").format(plan.nom, e))
        # Ménage : après une série réussie, mais aussi après un empilement
        # interrompu — ses fichiers à moitié faits ne resserviront pas, le
        # prochain essai repart de zéro. (Rien à faire après une finition seule.)
        if empilement and nettoyer:
            if bilan.connexion_perdue:
                faire_le_menage(plan, lambda *_: None)     # Siril n'est plus là
            else:
                faire_le_menage(plan, commande)
        elif not resultat.reussi and not bilan.connexion_perdue:
            try:
                commande("cd", chemin_siril(plan.nuit))
            except Exception:
                pass
        resultat.duree = time.time() - depart
        if bilan.arrete or bilan.connexion_perdue:
            break
    return bilan


# =============================================================================
#  ATELIER : la finition aux curseurs, en direct
# =============================================================================
#
#  Le principe : le script a déjà fait le « gros œuvre » (empilement, fond de
#  ciel, couleurs) et l'a mis de côté dans `base_….fit`. L'atelier relit cette
#  image, en fabrique une version réduite, et refait LUI-MÊME les calculs de
#  finition dessus (avec numpy) à chaque mouvement de curseur : c'est assez
#  léger pour être instantané.
#
#  Quand on enregistre, les MÊMES nombres sont donnés à Siril, qui refait le
#  travail sur l'image entière. Pour que l'aperçu ne mente pas, chaque calcul
#  ci-dessous recopie la formule de la commande Siril correspondante.

@dataclass
class Curseurs:
    """La position des curseurs de l'atelier (voir BORNES pour leurs limites)."""
    cadre: int = 100        # % du cadre gardé, autour du centre (50 = zoom ×2)
    vert: bool = True       # retirer la dominante verte
    lumiere: int = 16       # luminosité donnée au fond de ciel par l'étirement (en %)
    noir: int = 55          # part de ce fond qu'on rend noire (en %)
    contraste: int = 0      # -50 … +50 : assombrit ou éclaircit les tons moyens
    saturation: int = 25    # couleurs plus vives (en %)
    bruit: int = 50         # force du débruitage (en %, 0 = aucun) — à l'enregistrement

    def en_dict(self):
        return dict(self.__dict__)

    @classmethod
    def depuis(cls, d):
        """Curseurs relus d'un fichier : ce qui est absent ou hors limites
        reprend sa valeur d'origine."""
        c = cls()
        for cle, valeur in (d or {}).items():
            if cle == "vert":
                c.vert = bool(valeur)
            elif cle in BORNES:
                try:
                    bas, haut = BORNES[cle]
                    setattr(c, cle, min(haut, max(bas, int(valeur))))
                except (TypeError, ValueError):
                    pass
        return c


BORNES = {
    "cadre": (25, 100),
    "lumiere": (4, 40),
    "noir": (0, 100),
    "contraste": (-50, 50),
    "saturation": (0, 150),
    "bruit": (0, 100),
}

# Trois points de départ tout faits (le cadrage et le vert ne bougent pas)
AMBIANCES = {
    "naturel": dict(lumiere=16, noir=55, contraste=0, saturation=25),
    "contraste": dict(lumiere=20, noir=80, contraste=18, saturation=45),
    "doux": dict(lumiere=12, noir=35, contraste=-8, saturation=15),
}

# Formats d'enregistrement : (commande Siril, arguments en plus, extension)
FORMATS = {
    "png": ("savepng", [], ".png"),
    "jpg": ("savejpg", ["100"], ".jpg"),
    "tif": ("savetif", [], ".tif"),
}
NOM_ATELIER = "atelier.json"            # les curseurs de la dernière fois
SUFFIXE_ATELIER = "_atelier"            # <nom>_atelier.png, à côté de l'image empilée
ECRETAGE_OMBRES = -2.8                  # comme `autostretch` (en écarts-types)


def lire_image_fits(chemin):
    """Lit une image FITS couleur en entier.

    Renvoie un tableau numpy (3, hauteur, largeur) — un plan par couleur —
    de valeurs entre 0 et 1, première ligne en haut."""
    import numpy as np
    chemin = Path(chemin)
    entete = lire_entete(chemin)
    bitpix, naxis = entete.get("BITPIX"), entete.get("NAXIS")
    types = {-32: ">f4", -64: ">f8", 16: ">i2", 32: ">i4", 8: "u1"}
    if bitpix not in types or naxis not in (2, 3):
        raise ValueError(tr("image illisible (format FITS inattendu)"))
    largeur, hauteur = int(entete["NAXIS1"]), int(entete["NAXIS2"])
    plans = int(entete.get("NAXIS3", 1)) if naxis == 3 else 1
    # Les données commencent après l'en-tête, arrondi à des blocs de 2880 octets
    with open(chemin, "rb") as f:
        debut = 0
        while True:
            bloc = f.read(2880)
            if len(bloc) < 2880:
                raise ValueError(tr("image illisible (format FITS inattendu)"))
            debut += 2880
            if any(bloc[k * 80:k * 80 + 8] == b"END     " for k in range(36)):
                break
    brut = np.memmap(chemin, dtype=types[bitpix], mode="r", offset=debut,
                     shape=(plans, hauteur, largeur))
    image = np.empty((3, hauteur, largeur), dtype=np.float32)
    zero, echelle = float(entete.get("BZERO", 0) or 0), float(entete.get("BSCALE", 1) or 1)
    plein = {16: 65535.0, 32: 4294967295.0, 8: 255.0}.get(bitpix, 1.0)
    # Siril range les lignes de bas en haut (sauf mention contraire)
    sens = 1 if str(entete.get("ROWORDER", "BOTTOM-UP")).upper() == "TOP-DOWN" else -1
    for p in range(3):
        plan = brut[min(p, plans - 1)]              # noir et blanc : trois fois le même plan
        if bitpix > 0:
            image[p] = (plan[::sens].astype(np.float32) * echelle + zero) / plein
        else:
            image[p] = plan[::sens]
    del brut
    return image


def _rectangle_central(largeur, hauteur, part):
    """(x, y, largeur, hauteur) du rectangle central — le même calcul que `crop`."""
    if part >= 1:
        return 0, 0, largeur, hauteur
    w, h = max(16, int(largeur * part)), max(16, int(hauteur * part))
    return (largeur - w) // 2, (hauteur - h) // 2, w, h


def reduire(image, part=1.0, cote_max=1500):
    """La version qu'on affiche : le rectangle central voulu, réduit pour tenir
    dans `cote_max` (chaque point = la moyenne d'un carré de pixels).
    Renvoie un tableau (hauteur, largeur, 3)."""
    import numpy as np
    x, y, w, h = _rectangle_central(image.shape[2], image.shape[1], part)
    k = max(1, -(-max(w, h) // cote_max))            # division arrondie vers le haut
    h2, w2 = h // k, w // k
    zone = image[:, y:y + h2 * k, x:x + w2 * k]
    if k > 1:
        zone = zone.reshape(3, h2, k, w2, k).mean(axis=(2, 4))
    return np.ascontiguousarray(np.moveaxis(zone, 0, -1), dtype=np.float32)


def echantillon(image, part=1.0, points=400_000):
    """Un pixel sur N du même rectangle, SANS moyenne : il garde le vrai bruit
    de l'image, donc les statistiques que Siril mesurera sur l'image entière."""
    import numpy as np
    x, y, w, h = _rectangle_central(image.shape[2], image.shape[1], part)
    pas = max(1, int((w * h / points) ** 0.5))
    return np.ascontiguousarray(np.moveaxis(image[:, y:y + h:pas, x:x + w:pas], 0, -1))


def _sans_vert(image):
    """`rmgreen -nopreserve 0` : le vert ne dépasse plus la moyenne du rouge et du bleu."""
    import numpy as np
    sortie = image.copy()
    sortie[..., 1] = np.minimum(image[..., 1], (image[..., 0] + image[..., 2]) * 0.5)
    return sortie


def _mtf(x, milieu):
    """La « fonction de transfert des tons moyens » de Siril : une courbe qui
    garde 0 et 1 en place et amène la valeur `milieu` à 0,5."""
    return ((milieu - 1.0) * x) / ((2.0 * milieu - 1.0) * x - milieu)


def _mtf_siril(image, bas, milieu):
    """La commande `mtf bas milieu 1` : on coupe sous `bas`, puis la courbe."""
    import numpy as np
    x = np.clip((image - bas) / (1.0 - bas), 0.0, 1.0)
    return _mtf(x, milieu)


def mesurer_fond(mesure):
    """(coupure, fond) comme les mesure `autostretch -linked` : la médiane de
    l'image est son fond de ciel, l'écart « MAD » son bruit. On coupe un peu
    sous le fond (`coupure`) ; `fond` est ce qui reste du fond après coupure."""
    import numpy as np
    plat = mesure.reshape(-1, 3)
    mediane = np.median(plat, axis=0)
    mad = np.median(np.abs(plat - mediane), axis=0) * 1.4826
    coupure = max(0.0, float(np.mean(mediane + ECRETAGE_OMBRES * mad)))
    return coupure, max(1e-6, float(np.mean(mediane)) - coupure)


def nombres_atelier(fond_mesure, c: Curseurs) -> dict:
    """Traduit les curseurs en nombres pour Siril, d'après le fond mesuré."""
    coupure, fond = fond_mesure
    cible = c.lumiere / 100
    return {
        "bas1": coupure,
        # la courbe qui amène le fond de ciel à la luminosité demandée
        "milieu1": float(_mtf(fond / (1.0 - coupure), cible)),
        # Noir du ciel : on coupe une part du fond que l'étirement vient de poser
        "bas2": cible * c.noir / 100,
        "milieu2": 0.5 + c.contraste * 0.006,
        "saturation": c.saturation / 100,
    }


def _plus_vif(image, quantite, seuil):
    """La commande `satu` : la saturation (au sens « TSL ») est multipliée par
    1 + quantite, sauf dans le fond de ciel (plus sombre que `seuil`) pour ne
    pas colorer le bruit. La teinte et la clarté ne changent pas."""
    import numpy as np
    r, v, b = image[..., 0], image[..., 1], image[..., 2]
    haut, bas = np.maximum(np.maximum(r, v), b), np.minimum(np.minimum(r, v), b)
    somme, ecart = haut + bas, haut - bas
    # Saturation TSL = ecart / diviseur ; elle ne peut pas dépasser 1, donc le
    # gain est plafonné à diviseur / ecart.
    diviseur = np.where(somme <= 1.0, somme, 2.0 - somme)
    plafond = diviseur / np.maximum(ecart, 1e-9)
    gain = np.minimum(np.float32(1.0 + quantite), plafond)
    clarte = somme * np.float32(0.5)
    gain = np.where(clarte > seuil, gain, np.float32(1.0))[..., None]
    clarte = clarte[..., None]
    return clarte + (image - clarte) * gain


def rendu_atelier(lineaire, n: dict):
    """L'image finie (valeurs 0 à 1) à partir de l'image préparée et des nombres."""
    import numpy as np
    x = _mtf_siril(lineaire, n["bas1"], n["milieu1"])
    x = _mtf_siril(x, n["bas2"], n["milieu2"])
    if n["saturation"] > 0:
        vert = x[..., 1]
        seuil = float(np.median(vert) + vert.std())       # comme Siril : médiane + écart-type du vert
        x = _plus_vif(x, n["saturation"], seuil)
    return np.clip(x, 0.0, 1.0)


def image_de_depart(travail):
    """L'image que l'atelier ouvre : (fichier, calibree).

    De préférence celle mise de côté avec les choix affichés ; sinon la plus
    récente des images mises de côté ; sinon l'empilement brut (fond de ciel
    et couleurs non corrigés : `calibree` vaut alors False)."""
    plan = travail.plan
    for ext in (".fit", ".fits", ".fts"):
        f = plan.travail / (nom_base(travail) + ext)
        if f.is_file():
            return f, True
    autres = [f for f in plan.travail.glob("base_*") if f.suffix.lower() in FITS_EXTS] \
        if plan.travail.is_dir() else []
    if autres:
        return max(autres, key=lambda f: f.stat().st_mtime), True
    return fichier_lineaire(plan), False


def sortie_atelier(plan, fmt) -> Path:
    return plan.nuit / f"{plan.nom}{SUFFIXE_ATELIER}{FORMATS[fmt][2]}"


def programme_atelier(travail) -> list:
    """Les commandes Siril qui refont, sur l'image entière, ce que l'aperçu montre."""
    plan, a = travail.plan, travail.atelier
    c, n = a["curseurs"], a["nombres"]
    E = [Etape(tr("Ouverture de l'image"), [
        ["cd", chemin_siril(plan.travail)],
        ["load", chemin_siril(a["base"])]])]
    if c.cadre < 100:
        E.append(Etape(tr("Cadrage final"), [],
                       calcul=lambda largeur, hauteur, part=c.cadre / 100:
                       [_recadrage_central(largeur, hauteur, part)]))
    if c.vert:
        # Enregistrer puis recharger : voir programme_finition (Siril 1.4.4)
        tampon = chemin_siril(plan.travail / NOM_TAMPON)
        E.append(Etape(tr("Dominante verte"),
                       [["rmgreen", "-nopreserve", "0"], ["save", tampon], ["load", tampon]]))
    E.append(Etape(tr("Étirement"), [["mtf", f"{n['bas1']:.6f}", f"{n['milieu1']:.6f}", "1"]]))
    if n["bas2"] > 0 or abs(n["milieu2"] - 0.5) > 1e-6:
        E.append(Etape(tr("Noir du ciel"), [["mtf", f"{n['bas2']:.4f}", f"{n['milieu2']:.4f}", "1"]]))
    if c.bruit > 0:
        E.append(Etape(tr("Débruitage"), [["denoise", "-nocosmetic", f"-mod={c.bruit / 100:.2f}"]],
                       fatale=False, si_echec=tr("Débruitage : filtre non appliqué.")))
    if n["saturation"] > 0:
        E.append(Etape(tr("Couleurs plus vives"), [["satu", f"{n['saturation']:.2f}", "1"]],
                       fatale=False, si_echec=tr("Couleurs plus vives : filtre non appliqué.")))
    commande, plus, _ext = FORMATS[a["format"]]
    sortie = sortie_atelier(plan, a["format"])
    E.append(Etape(tr("Enregistrement de l'image finie"), [
        [commande, chemin_siril(sortie.with_suffix("")), *plus],
        ["cd", chemin_siril(plan.nuit)],
        ["close"]]))
    return E


def lire_curseurs(plan) -> Curseurs:
    """Les curseurs de la dernière fois pour cette cible (ceux d'origine sinon)."""
    try:
        return Curseurs.depuis(json.loads((plan.travail / NOM_ATELIER).read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return Curseurs()


def garder_curseurs(plan, c: Curseurs):
    try:
        (plan.travail / NOM_ATELIER).write_text(json.dumps(c.en_dict()), encoding="utf-8")
    except OSError:
        pass


# =============================================================================
#  INTERFACE (Siril + Qt) — rien au-dessus de cette ligne n'en dépend
# =============================================================================

import sirilpy as s
from sirilpy import SirilConnectionError

# Installe PyQt6 dans le venv du script si nécessaire (protégé : si on est
# hors-ligne mais que PyQt6 est déjà là, l'import ci-dessous fonctionne quand même).
try:
    s.ensure_installed("PyQt6")
except Exception:
    pass

from PyQt6.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QCheckBox, QGroupBox, QComboBox, QTextEdit, QFileDialog,
    QMessageBox, QDialog, QTextBrowser, QProgressBar, QScrollArea, QFrame,
    QListWidget, QListWidgetItem, QSlider, QGraphicsOpacityEffect,
)
from PyQt6.QtCore import (
    QUrl, QThread, pyqtSignal, Qt, QEvent, QTimer, QPropertyAnimation,
    QEasingCurve, pyqtProperty, QRectF, QPointF, QPoint,
)
from PyQt6.QtGui import (
    QDesktopServices, QPixmap, QImage, QPainter, QColor, QPen, QBrush,
    QPainterPath, QLinearGradient,
)


class ProcessingWorker(QThread):
    """Exécute les séries dans un thread séparé pour ne pas figer la fenêtre.

    Toute la mécanique est dans `executer` (le moteur) ; ce thread ne fait que
    la brancher sur Siril et sur les signaux Qt.

    Règle de sécurité (API sirilpy expérimentale) : SEUL ce thread touche la
    connexion Siril. Le thread principal ne fait que réagir aux signaux ci-dessous
    pour mettre à jour l'affichage — il n'appelle jamais siril.* pendant un run.
    """

    sig_log = pyqtSignal(str)            # ligne à ajouter au journal
    sig_progress = pyqtSignal(int, int)  # (commandes faites, total)
    sig_phase = pyqtSignal(str)          # libellé de l'étape en cours
    sig_done = pyqtSignal(object)        # le Bilan du moteur

    def __init__(self, siril, travaux, nettoyer):
        super().__init__()
        self.siril = siril
        self.travaux = travaux
        self.nettoyer = nettoyer
        self._stop = False

    def request_stop(self):
        """Demande l'arrêt : il prend effet à la fin de la commande en cours."""
        self._stop = True

    def _emit_log(self, msg):
        self.sig_log.emit(msg)
        try:
            self.siril.log(msg)
        except Exception:
            pass

    def _commande(self, *mots):
        try:
            self.siril.cmd(*mots)
        except SirilConnectionError:
            raise
        except Exception as e:
            if ressemble_a_une_coupure(e):
                raise SirilConnectionError(str(e)) from e
            raise

    def _taille(self):
        """(largeur, hauteur) de l'image chargée ; sirilpy donne (canaux, hauteur, largeur)."""
        forme = self.siril.get_image_shape()
        return forme[-1], forme[-2]

    def run(self):
        try:
            bilan = executer(
                self.travaux, self._commande,
                journal=self._emit_log,
                phase=self.sig_phase.emit,
                progres=self.sig_progress.emit,
                arret=lambda: self._stop,
                nettoyer=self.nettoyer,
                connexion_perdue=(SirilConnectionError,),
                taille=self._taille)
        except Exception as e:           # ne jamais laisser la fenêtre bloquée
            bilan = Bilan(connexion_perdue="")
            bilan.resultats = [Resultat(t, erreur=tr("erreur inattendue : {}").format(e)) for t in self.travaux]
        self.sig_done.emit(bilan)


_NUIT_DATEE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def derniere_nuit(racine: Path):
    """Le dossier daté le plus récent (AAAA-MM-JJ) qui contient des photos."""
    try:
        nuits = sorted((d for d in racine.iterdir()
                        if d.is_dir() and _NUIT_DATEE.match(d.name)
                        and trouver_sous_dossier(d, "lights") is not None),
                       key=lambda d: d.name, reverse=True)
    except OSError:
        return None
    return nuits[0] if nuits else None


LARGEUR_NOM = 190       # largeur de la colonne des noms de réglages
AIDE_VIDE = tr("💡  Passe la souris sur un réglage pour savoir à quoi il sert.")

# Couleurs du thème (reprises dans la feuille de style et dans le code)
VERT, ORANGE, ROUGE, GRIS, ACCENT = "#3ba55d", "#d9822b", "#d83c3c", "#8a92a8", "#5b6cff"


class Tuile(QFrame):
    """Un compteur de la nuit : grand chiffre, libellé, état en couleur."""

    def __init__(self, icone, libelle):
        super().__init__()
        self.setObjectName("tuile")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(2)
        self.chiffre = QLabel("—")
        self.chiffre.setObjectName("tuileChiffre")
        self.titre = QLabel(f"{icone}  {libelle}")
        self.titre.setObjectName("tuileTitre")
        self.etat = QLabel("")
        self.etat.setObjectName("tuileEtat")
        self.etat.setWordWrap(True)
        lay.addWidget(self.chiffre)
        lay.addWidget(self.titre)
        lay.addWidget(self.etat)

    def regler(self, n, etat, couleur):
        self.chiffre.setText(str(n) if n else "—")
        self.etat.setText(etat)
        self.setStyleSheet(f"QFrame#tuile {{ border-top: 3px solid {couleur}; }}"
                           f"QLabel#tuileEtat {{ color: {couleur}; }}")


class CarteCible(QFrame):
    """Une série de la nuit : case à cocher, résumé, badges de calibration."""

    def __init__(self, plan, cochee, quand_change, atelier=None):
        super().__init__()
        self.setObjectName("carteCible")
        self.plan = plan
        g = plan.groupe
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(6)

        haut = QHBoxLayout()
        self.case = QCheckBox(g.cible or plan.nom)
        self.case.setObjectName("carteTitre")
        self.case.setChecked(cochee)
        self.case.toggled.connect(quand_change)
        haut.addWidget(self.case, 1)
        details = [f"{len(g.photos)} photos"]
        if g.pose is not None:
            details.append(f"{g.pose:g} s")
            minutes = len(g.photos) * g.pose / 60
            details.append(f"{minutes / 60:.1f} h" if minutes >= 60 else tr("{} min au total").format(format(minutes, '.0f')))
        if g.gain is not None:
            details.append(f"gain {g.gain}")
        if g.consigne is not None:
            details.append(f"{g.consigne:g} °C")
        info = QLabel(" · ".join(details))
        info.setObjectName("carteInfo")
        haut.addWidget(info)
        # L'atelier : les curseurs en direct, dès que la série est empilée
        self.atelier_btn = QPushButton(tr("🎨  Atelier"))
        self.atelier_btn.setObjectName("ghost")
        self.atelier_btn.setToolTip(tr("Régler la finition avec des curseurs, en voyant l'image changer"))
        self.atelier_btn.setVisible(False)
        if atelier is not None:
            self.atelier_btn.clicked.connect(lambda: atelier(plan))
        haut.addWidget(self.atelier_btn)
        lay.addLayout(haut)

        badges = QHBoxLayout()
        badges.setSpacing(6)
        if plan.darks:
            badges.addWidget(self._badge(tr("Darks de la nuit ✓"), VERT))
        elif plan.dark_biblio is not None:
            badges.addWidget(self._badge(tr("Darks bibliothèque ✓"), VERT))
        else:
            badges.addWidget(self._badge(tr("Sans darks"), ORANGE))
        badges.addWidget(self._badge("Flats ✓", VERT) if plan.flats
                         else self._badge(tr("Sans flats"), ORANGE))
        if plan.capteur_spcc:
            badges.addWidget(self._badge(tr("Couleurs : {}").format(plan.capteur_spcc), GRIS))
        if g.ecartees:
            badges.addWidget(self._badge(tr("{} écartées (refroidissement)").format(len(g.ecartees)), GRIS))
        self.badge_empile = self._badge(tr("Déjà empilée → finition seule"), ACCENT)
        self.badge_empile.setVisible(False)
        badges.addWidget(self.badge_empile)
        badges.addStretch(1)
        lay.addLayout(badges)

        sortie = QLabel(f"→ {plan.nom}.fit · {plan.nom}_processed.tif")
        sortie.setObjectName("carteSortie")
        lay.addWidget(sortie)

    def montrer_etat(self, deja_empilee):
        self.badge_empile.setVisible(bool(deja_empilee))
        self.atelier_btn.setVisible(fichier_lineaire(self.plan) is not None)

    @staticmethod
    def _badge(texte, couleur):
        b = QLabel(texte)
        b.setStyleSheet(f"color:{couleur}; border:1px solid {couleur}; border-radius:9px;"
                        "padding:1px 8px; font-size:9pt;")
        return b


# =============================================================================
#  L'ATELIER : la fenêtre des curseurs
# =============================================================================

class Chargeur(QThread):
    """Lit l'image de départ sans figer la fenêtre (elle pèse ~140 Mo)."""

    pret = pyqtSignal(object)     # (image entière, aperçu réduit) — ou l'erreur

    def __init__(self, fichier):
        super().__init__()
        self.fichier = fichier

    def run(self):
        try:
            image = lire_image_fits(self.fichier)
            self.pret.emit((image, reduire(image)))
        except Exception as e:
            self.pret.emit(e)


class CielEtoile(QWidget):
    """Un fond de nuit dont les étoiles scintillent doucement — le même esprit
    que la fenêtre « Ma soirée » du plugin N.I.N.A.

    Chaque étoile a sa place, sa taille, et son propre rythme : une simple
    sinusoïde fait monter et descendre son éclat."""

    def __init__(self, nombre=110):
        super().__init__()
        import random
        hasard = random.Random(7)             # toujours le même ciel
        self._etoiles = [(hasard.random(), hasard.random(), 0.5 + hasard.random() * 1.1,
                          hasard.random() * 6.28, 0.5 + hasard.random() * 1.6)
                         for _ in range(nombre)]
        self._temps = 0.0
        self._minuteur = QTimer(self)
        self._minuteur.setInterval(50)        # 20 images par seconde suffisent
        self._minuteur.timeout.connect(self._tic)

    def showEvent(self, e):
        self._minuteur.start()
        super().showEvent(e)

    def hideEvent(self, e):
        self._minuteur.stop()
        super().hideEvent(e)

    def _tic(self):
        self._temps += 0.05
        self.update()

    def peindre_ciel(self, p):
        import math
        r = self.rect()
        degrade = QLinearGradient(0, 0, 0, r.height())
        degrade.setColorAt(0.0, QColor("#080a14"))
        degrade.setColorAt(1.0, QColor("#111527"))
        p.fillRect(r, QBrush(degrade))
        p.setPen(Qt.PenStyle.NoPen)
        for x, y, taille, phase, vitesse in self._etoiles:
            eclat = 0.25 + 0.75 * (0.5 + 0.5 * math.sin(self._temps * vitesse + phase))
            p.setBrush(QColor(225, 232, 255, int(210 * eclat)))
            p.drawEllipse(QPointF(x * r.width(), y * r.height()), taille, taille)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.peindre_ciel(p)
        p.end()


class VueImage(CielEtoile):
    """L'image en grand, posée sur le ciel étoilé."""

    def __init__(self):
        super().__init__()
        self.setMinimumSize(520, 380)
        self._image = None          # QImage à afficher
        self._lisse = True
        self._cache = None          # (taille, QPixmap déjà mise à l'échelle)
        self._voile = 0.0           # 0 = image invisible, 1 = pleinement visible
        self.message = ""           # texte au centre (chargement, erreur)
        self.etiquette = ""         # petite pastille en haut à gauche (« AVANT »)

    # Qt sait animer une « propriété » : il lui suffit de pouvoir la lire et l'écrire
    def _lire_voile(self):
        return self._voile

    def _ecrire_voile(self, v):
        self._voile = v
        self.update()

    voile = pyqtProperty(float, _lire_voile, _ecrire_voile)

    def montrer(self, image, lisse=True):
        premiere = self._image is None
        self._image, self._lisse, self._cache = image, lisse, None
        if premiere:                # l'image apparaît en fondu, une seule fois
            self._fondu = QPropertyAnimation(self, b"voile", self)
            self._fondu.setDuration(700)
            self._fondu.setStartValue(0.0)
            self._fondu.setEndValue(1.0)
            self._fondu.setEasingCurve(QEasingCurve.Type.OutCubic)
            self._fondu.start()
        self.update()

    def resizeEvent(self, e):
        self._cache = None
        super().resizeEvent(e)

    def paintEvent(self, _e):
        import math
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.peindre_ciel(p)
        marge = 22
        zone = QRectF(self.rect()).adjusted(marge, marge, -marge, -marge)
        if self._image is not None and zone.width() > 10 and zone.height() > 10:
            taille = self._image.size().scaled(int(zone.width()), int(zone.height()),
                                               Qt.AspectRatioMode.KeepAspectRatio)
            if self._cache is None or self._cache[0] != taille:
                mode = (Qt.TransformationMode.SmoothTransformation if self._lisse
                        else Qt.TransformationMode.FastTransformation)
                self._cache = (taille, QPixmap.fromImage(self._image.scaled(
                    taille, Qt.AspectRatioMode.IgnoreAspectRatio, mode)))
            cadre = QRectF(zone.x() + (zone.width() - taille.width()) / 2,
                           zone.y() + (zone.height() - taille.height()) / 2,
                           taille.width(), taille.height())
            p.setOpacity(self._voile)
            # Un halo discret derrière l'image, puis l'image aux coins arrondis
            for i, alpha in enumerate((26, 16, 8)):
                p.setPen(QPen(QColor(91, 108, 255, alpha), 2 + i * 3))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRoundedRect(cadre.adjusted(-i * 2, -i * 2, i * 2, i * 2), 12, 12)
            forme = QPainterPath()
            forme.addRoundedRect(cadre, 10, 10)
            p.save()
            p.setClipPath(forme)
            p.drawPixmap(cadre.topLeft(), self._cache[1])
            p.restore()
            if self.etiquette:
                police = p.font()
                police.setBold(True)
                p.setFont(police)
                largeur = p.fontMetrics().horizontalAdvance(self.etiquette) + 24
                pastille = QRectF(cadre.x() + 12, cadre.y() + 12, largeur, 28)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(10, 12, 20, 215))
                p.drawRoundedRect(pastille, 14, 14)
                p.setPen(QColor("#ffd9a8"))
                p.drawText(pastille, Qt.AlignmentFlag.AlignCenter, self.etiquette)
            p.setOpacity(1.0)
        if self.message:
            # Trois points qui tournent au-dessus du texte : « je travaille »
            centre = QPointF(self.width() / 2, self.height() / 2 - 34)
            p.setPen(Qt.PenStyle.NoPen)
            for i in range(3):
                angle = self._temps * 3.2 + i * 2.094
                p.setBrush(QColor(91, 108, 255, 230 - i * 60))
                p.drawEllipse(centre + QPointF(18 * math.cos(angle), 18 * math.sin(angle)), 4.5, 4.5)
            p.setPen(QColor("#cfd5e6"))
            p.drawText(QRectF(0, self.height() / 2, self.width(), 60),
                       Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop, self.message)
        p.end()


class Histogramme(QWidget):
    """La répartition des luminosités de l'image, couleur par couleur : à gauche
    les pixels sombres (le fond de ciel), à droite les brillants (les étoiles)."""

    def __init__(self):
        super().__init__()
        self.setFixedHeight(62)
        self._courbes = None

    def regler(self, octets):
        import numpy as np
        petit = octets[::3, ::3].reshape(-1, 3)
        courbes = []
        for k in range(3):
            compte = np.bincount(petit[:, k] >> 1, minlength=128).astype(np.float32)
            courbes.append(np.sqrt(compte))          # racine : les petites bosses restent visibles
        haut = max(1.0, max(float(c[1:-1].max()) for c in courbes))
        self._courbes = [np.minimum(c / haut, 1.0) for c in courbes]
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QPen(QColor("#262a38"), 1))
        p.setBrush(QColor("#0b0e14"))
        p.drawRoundedRect(r, 8, 8)
        if self._courbes is not None:
            forme = QPainterPath()
            forme.addRoundedRect(r, 8, 8)
            p.setClipPath(forme)
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)   # les couleurs s'additionnent
            p.setPen(Qt.PenStyle.NoPen)
            bas, pas = r.bottom(), r.width() / 127.0
            for courbe, couleur in zip(self._courbes, ((235, 70, 70), (70, 215, 100), (80, 120, 255))):
                trace = QPainterPath()
                trace.moveTo(r.left(), bas)
                for i, v in enumerate(courbe):
                    trace.lineTo(r.left() + i * pas, bas - float(v) * (r.height() - 6))
                trace.lineTo(r.right(), bas)
                p.setBrush(QColor(*couleur, 150))
                p.drawPath(trace)
        p.end()


class Curseur(QWidget):
    """Un réglage de l'atelier : son nom, sa valeur, la glissière, et une ligne
    d'explication. Double-clic = retour à la valeur d'origine."""

    change = pyqtSignal()

    def __init__(self, cle, titre, aide, defaut, texte=None, aide_visible=False):
        super().__init__()
        self.cle, self.defaut = cle, defaut
        self._texte = texte or (lambda v: f"{v} %")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        haut = QHBoxLayout()
        nom = QLabel(titre)
        nom.setObjectName("curseurNom")
        haut.addWidget(nom, 1)
        self.valeur_lbl = QLabel("")
        self.valeur_lbl.setObjectName("curseurValeur")
        haut.addWidget(self.valeur_lbl)
        lay.addLayout(haut)
        self.glissiere = QSlider(Qt.Orientation.Horizontal)
        self.glissiere.setRange(*BORNES[cle])
        self.glissiere.setPageStep(5)
        self.glissiere.setValue(defaut)
        self.glissiere.valueChanged.connect(self._bouge)
        self.glissiere.sliderReleased.connect(self.change.emit)
        lay.addWidget(self.glissiere)
        if aide_visible:
            note = QLabel(aide)
            note.setObjectName("curseurAide")
            note.setWordWrap(True)
            lay.addWidget(note)
        # L'explication vient en bulle, pour que tous les curseurs tiennent à l'écran
        self.setToolTip(aide + chr(10) + tr("Double-clic : revenir à la valeur d'origine"))
        self._anim = None
        self._bouge(defaut)

    def _bouge(self, v):
        self.valeur_lbl.setText(self._texte(v))
        self.change.emit()

    def valeur(self):
        return self.glissiere.value()

    def en_mouvement(self):
        return self.glissiere.isSliderDown() or (
            self._anim is not None and self._anim.state() == QPropertyAnimation.State.Running)

    def aller(self, v, anime=True):
        """Amène la glissière à `v` — en la faisant glisser, pour qu'on la voie bouger."""
        if not anime or v == self.valeur():
            self.glissiere.setValue(v)
            return
        self._anim = QPropertyAnimation(self.glissiere, b"value", self)
        self._anim.setDuration(380)
        self._anim.setEndValue(v)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.finished.connect(self.change.emit)
        self._anim.start()

    def mouseDoubleClickEvent(self, _e):
        self.aller(self.defaut)


class AtelierWindow(QWidget):
    """L'atelier : l'image en grand, des curseurs, et le résultat en direct.

    Rien ici ne parle à Siril tant qu'on ne clique pas sur « Enregistrer » :
    l'aperçu est calculé par le moteur (numpy) sur une image réduite."""

    def __init__(self, principal, travail, base, calibree):
        super().__init__()
        self.principal, self.travail, self.base = principal, travail, base
        self.plan = travail.plan
        self.setObjectName("window")
        self.setWindowTitle(tr("Atelier — {}").format(self.plan.nom))
        self.setMinimumSize(1040, 680)
        self.setStyleSheet(principal._stylesheet())

        self.image = None           # l'image entière (3, hauteur, largeur), linéaire
        self.apercu = None          # la même, réduite pour l'écran
        # Ce qui ne dépend que du cadrage et du vert, gardé d'un calcul à l'autre :
        self._prep_cle = self._fond = self._leger = self._fin = None
        self._format = "png"
        self._worker = None
        self._sortie = None
        self._avant = False

        # Deux minuteurs : l'un regroupe les mouvements de curseur (un seul
        # calcul par passage dans la boucle de Qt), l'autre refait l'image en
        # pleine finesse dès qu'on lâche le curseur.
        self._bientot = QTimer(self)
        self._bientot.setSingleShot(True)
        self._bientot.timeout.connect(self._calculer)
        self._net = QTimer(self)
        self._net.setSingleShot(True)
        self._net.timeout.connect(lambda: self._calculer(net=True))

        self._build_ui(calibree)
        self._poser(lire_curseurs(self.plan), anime=False)

        self.vue.message = tr("Ouverture de l'image…")
        self._chargeur = Chargeur(base)
        self._chargeur.pret.connect(self._image_prete)
        self._chargeur.start()

        # La fenêtre apparaît en fondu
        self.setWindowOpacity(0.0)
        self._apparition = QPropertyAnimation(self, b"windowOpacity", self)
        self._apparition.setDuration(320)
        self._apparition.setEndValue(1.0)
        self._apparition.start()

    # ------------------------------------------------------------------ écran
    def _build_ui(self, calibree):
        racine = QVBoxLayout(self)
        racine.setContentsMargins(0, 0, 0, 0)
        racine.setSpacing(0)

        entete = QWidget()
        entete.setObjectName("header")
        h = QHBoxLayout(entete)
        h.setContentsMargins(22, 12, 22, 12)
        titres = QVBoxLayout()
        titres.setSpacing(0)
        titre = QLabel(tr("🎨  Atelier — {}").format(self.plan.nom))
        titre.setObjectName("title")
        self.sous_titre = QLabel(tr("Bouge les curseurs : l'image change tout de suite. Rien n'est écrit tant que tu n'enregistres pas."))
        self.sous_titre.setObjectName("subtitle")
        titres.addWidget(titre)
        titres.addWidget(self.sous_titre)
        h.addLayout(titres, 1)
        self.avant_btn = QPushButton(tr("👁  Maintenir : avant / après"))
        self.avant_btn.setObjectName("ghost")
        self.avant_btn.setToolTip(tr("Tant que tu appuies, tu vois l'image avec les réglages d'origine"))
        self.avant_btn.pressed.connect(lambda: self._montrer_avant(True))
        self.avant_btn.released.connect(lambda: self._montrer_avant(False))
        h.addWidget(self.avant_btn)
        fermer = QPushButton(tr("Fermer"))
        fermer.setObjectName("ghost")
        fermer.clicked.connect(self.close)
        h.addWidget(fermer)
        racine.addWidget(entete)

        corps = QHBoxLayout()
        corps.setContentsMargins(0, 0, 0, 0)
        corps.setSpacing(0)
        self.vue = VueImage()
        corps.addWidget(self.vue, 1)

        # ---- Le panneau des curseurs (il défile si la fenêtre est petite)
        defile = QScrollArea()
        defile.setObjectName("scroll")
        defile.setWidgetResizable(True)
        defile.setFrameShape(QFrame.Shape.NoFrame)
        defile.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        colonne = QWidget()
        colonne.setObjectName("content")
        colonne.setFixedWidth(396)
        col = QVBoxLayout(colonne)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        panneau = QWidget()
        panneau.setObjectName("content")
        lay = QVBoxLayout(panneau)
        lay.setContentsMargins(16, 14, 16, 8)
        lay.setSpacing(10)

        if not calibree:
            alerte = QLabel(tr("⚠  Cette image n'a pas encore eu son fond de ciel retiré ni ses couleurs calibrées : "
                               "lance d'abord le traitement une fois, puis reviens ici."))
            alerte.setObjectName("alerte")
            alerte.setWordWrap(True)
            lay.addWidget(alerte)

        self.histo = Histogramme()
        lay.addWidget(self.histo)

        # Les ambiances : trois points de départ
        carte = QFrame()
        carte.setObjectName("carte")
        ligne = QHBoxLayout(carte)
        ligne.setContentsMargins(14, 10, 14, 10)
        ligne.setSpacing(8)
        t = QLabel(tr("Départ"))
        t.setObjectName("curseurNom")
        t.setToolTip(tr("Trois points de départ tout faits : les curseurs s'y placent d'eux-mêmes"))
        ligne.addWidget(t)
        for cle, nom in (("naturel", tr("Naturel")), ("contraste", tr("Contrasté")), ("doux", tr("Doux"))):
            b = QPushButton(nom)
            b.setObjectName("puce")
            b.clicked.connect(lambda _=False, c=cle: self._ambiance(c))
            ligne.addWidget(b, 1)
        lay.addWidget(carte)

        # Les curseurs
        carte = QFrame()
        carte.setObjectName("carte")
        cl = QVBoxLayout(carte)
        cl.setContentsMargins(14, 12, 14, 10)
        cl.setSpacing(9)
        d = Curseurs()
        signe = lambda v: f"{v:+d}" if v else "0"
        self.curseurs = {
            "lumiere": Curseur("lumiere", tr("Luminosité"), tr("Fait sortir les parties faibles (l'« étirement »)."), d.lumiere),
            "noir": Curseur("noir", tr("Noir du ciel"), tr("Assombrit le fond. Trop fort, il avale les extensions faibles."), d.noir),
            "contraste": Curseur("contraste", tr("Contraste"), tr("À droite : plus de relief. À gauche : plus doux."), d.contraste, signe),
            "saturation": Curseur("saturation", tr("Couleurs"), tr("Rend les couleurs plus vives, sans colorer le fond."), d.saturation,
                                  lambda v: f"+{v} %"),
            "cadre": Curseur("cadre", tr("Cadrage"), tr("Resserre autour du centre de l'image."), d.cadre,
                             lambda v: tr("image entière") if v >= 100 else tr("zoom ×{}").format(format(100 / v, ".1f"))),
            "bruit": Curseur("bruit", tr("Anti-bruit"), tr("Lisse le grain. Appliqué par Siril à l'enregistrement (pas visible ici)."), d.bruit,
                             lambda v: tr("aucun") if v == 0 else f"{v} %", aide_visible=True),
        }
        # Le cadrage se lit à l'envers : plus on va à droite, plus on zoome
        self.curseurs["cadre"].glissiere.setInvertedAppearance(True)
        for cur in self.curseurs.values():
            cur.change.connect(self._rafraichir)
            cl.addWidget(cur)
        self.vert_check = QCheckBox(tr("Retirer la dominante verte"))
        self.vert_check.setChecked(True)
        self.vert_check.toggled.connect(self._rafraichir)
        cl.addWidget(self.vert_check)
        raz = QPushButton(tr("↺  Tout remettre d'origine"))
        raz.setObjectName("lien")
        raz.clicked.connect(lambda: self._poser(Curseurs()))
        cl.addWidget(raz, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(carte)
        lay.addStretch(1)
        defile.setWidget(panneau)
        col.addWidget(defile, 1)

        # Enregistrer : hors de la zone qui défile, donc toujours sous les yeux
        carte = QWidget()
        carte.setObjectName("pied")
        cl = QVBoxLayout(carte)
        cl.setContentsMargins(16, 12, 16, 14)
        cl.setSpacing(8)
        ligne = QHBoxLayout()
        ligne.setSpacing(0)
        self.format_btns = {}
        for i, (cle, nom) in enumerate((("png", "PNG"), ("jpg", "JPG"), ("tif", "TIFF"))):
            b = QPushButton(nom)
            b.setObjectName("segment")
            b.setCheckable(True)
            b.setProperty("place", ("gauche", "milieu", "droite")[i])
            b.clicked.connect(lambda _=False, c=cle: self._choisir_format(c))
            ligne.addWidget(b, 1)
            self.format_btns[cle] = b
        cl.addLayout(ligne)
        self.format_lbl = QLabel("")
        self.format_lbl.setObjectName("curseurAide")
        self.format_lbl.setWordWrap(True)
        self.format_lbl.setMinimumHeight(58)
        cl.addWidget(self.format_lbl)
        self.save_btn = QPushButton(tr("💾   Enregistrer"))
        self.save_btn.setObjectName("primary")
        self.save_btn.setEnabled(False)
        self.save_btn.clicked.connect(self._enregistrer)
        cl.addWidget(self.save_btn)
        self.progres = QProgressBar()
        self.progres.setTextVisible(False)
        self.progres.setFixedHeight(8)
        self.progres.setVisible(False)
        cl.addWidget(self.progres)
        self.etat_lbl = QLabel("")
        self.etat_lbl.setObjectName("curseurAide")
        self.etat_lbl.setWordWrap(True)
        self.etat_lbl.setVisible(False)
        cl.addWidget(self.etat_lbl)
        self.apres = QWidget()
        al = QHBoxLayout(self.apres)
        al.setContentsMargins(0, 0, 0, 0)
        ouvrir = QPushButton(tr("Ouvrir l'image"))
        ouvrir.clicked.connect(lambda: self._sortie and QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._sortie))))
        al.addWidget(ouvrir)
        dossier = QPushButton(tr("Ouvrir le dossier"))
        dossier.setObjectName("ghost")
        dossier.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.plan.nuit))))
        al.addWidget(dossier)
        al.addStretch(1)
        self.apres.setVisible(False)
        cl.addWidget(self.apres)
        col.addWidget(carte)
        corps.addWidget(colonne)
        racine.addLayout(corps, 1)

        # Le petit message qui monte en bas de l'image (« Enregistré ! »)
        self.toast = QLabel("", self)
        self.toast.setObjectName("toast")
        self.toast.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.toast.setVisible(False)
        self._toast_effet = QGraphicsOpacityEffect(self.toast)
        self.toast.setGraphicsEffect(self._toast_effet)
        self._choisir_format("png")

    FORMATS_TEXTE = {
        "png": lambda: tr("⭐ PNG 16 bits — la meilleure qualité : aucune perte, toutes les nuances. "
                          "Gros fichier (environ 60 Mo). Conseillé pour garder ton image."),
        "jpg": lambda: tr("JPG qualité maximale — léger (environ 10 Mo), parfait pour envoyer ou publier. "
                          "Une très légère perte, invisible à l'œil."),
        "tif": lambda: tr("TIFF 16 bits — sans perte aussi. À choisir si tu veux encore retoucher "
                          "l'image dans Photoshop, GIMP ou Lightroom."),
    }

    def _choisir_format(self, cle):
        self._format = cle
        for c, b in self.format_btns.items():
            b.setChecked(c == cle)
        self.format_lbl.setText(self.FORMATS_TEXTE[cle]() + "\n→ " + sortie_atelier(self.plan, cle).name)

    # --------------------------------------------------------------- curseurs
    def _lire(self) -> Curseurs:
        c = Curseurs(vert=self.vert_check.isChecked())
        for cle, cur in self.curseurs.items():
            setattr(c, cle, cur.valeur())
        return c

    def _poser(self, c: Curseurs, anime=True):
        for cle, cur in self.curseurs.items():
            cur.aller(getattr(c, cle), anime)
        self.vert_check.setChecked(c.vert)

    def _ambiance(self, cle):
        for nom, valeur in AMBIANCES[cle].items():
            self.curseurs[nom].aller(valeur)

    # ----------------------------------------------------------------- aperçu
    def _image_prete(self, resultat):
        self._chargeur.wait()
        if isinstance(resultat, Exception):
            self.vue.message = tr("Impossible d'ouvrir l'image : {}").format(resultat)
            self.vue.update()
            return
        self.image, self.apercu = resultat
        hauteur, largeur = self.image.shape[1:]
        self.vue.message = ""
        self.sous_titre.setText(tr("{} — {} × {} pixels. Rien n'est écrit tant que tu n'enregistres pas.").format(
            self.base.name, largeur, hauteur))
        self.save_btn.setEnabled(True)
        self._calculer(net=True)

    def _rafraichir(self, *_):
        if self.apercu is not None and not self._bientot.isActive():
            self._bientot.start(0)

    def _rendre(self, c, net):
        """L'image (octets rouge-vert-bleu) pour ces curseurs."""
        import numpy as np
        cle, part = (c.cadre, c.vert), c.cadre / 100
        if cle != self._prep_cle:
            mesure = echantillon(self.image, part)
            x, y, w, h = _rectangle_central(self.apercu.shape[1], self.apercu.shape[0], part)
            leger = self.apercu[y:y + h:2, x:x + w:2]      # un point sur deux : 4 fois plus rapide
            if c.vert:
                mesure, leger = _sans_vert(mesure), _sans_vert(leger)
            self._fond, self._leger, self._fin = mesurer_fond(mesure), leger, None
            self._prep_cle = cle
        if net and self._fin is None:
            # Image fine : en zoomant, on repart de l'image entière pour rester net
            fin = self.apercu if c.cadre >= 100 else reduire(self.image, part)
            self._fin = _sans_vert(fin) if c.vert else fin
        image = rendu_atelier(self._fin if net else self._leger, nombres_atelier(self._fond, c))
        return np.ascontiguousarray((image * 255.0 + 0.5).astype(np.uint8))

    def _calculer(self, net=False):
        if self.apercu is None or self._avant:
            return
        # Pendant qu'un curseur bouge : image allégée, pour rester fluide.
        bouge = any(cur.en_mouvement() for cur in self.curseurs.values())
        net = net or not bouge
        octets = self._rendre(self._lire(), net)
        self._afficher(octets, net)
        self.histo.regler(octets)
        if not net:
            self._net.start(160)

    def _afficher(self, octets, lisse=True):
        h, w = octets.shape[:2]
        # .copy() : l'image Qt garde ses propres octets (le tableau numpy peut disparaître)
        self.vue.montrer(QImage(octets.data, w, h, 3 * w, QImage.Format.Format_RGB888).copy(), lisse)

    def _montrer_avant(self, avant):
        if self.apercu is None:
            return
        self._avant = avant
        if avant:
            origine = Curseurs(cadre=self.curseurs["cadre"].valeur())
            self.vue.etiquette = tr("AVANT — réglages d'origine")
            self._afficher(self._rendre(origine, True))
        else:
            self.vue.etiquette = ""
            self._calculer(net=True)

    # ----------------------------------------------------------- enregistrer
    def _enregistrer(self):
        if self.apercu is None or self._worker is not None:
            return
        if not self.principal.connected or self.principal._worker is not None:
            self._dire(tr("Siril est occupé ou déconnecté : réessaie dans un instant."), ORANGE)
            return
        c = self._lire()
        garder_curseurs(self.plan, c)
        self._rendre(c, False)                         # met à jour la mesure du fond de ciel
        t = Travail(self.plan, self.travail.pipeline, self.travail.empilement, self.travail.finition,
                    finition_seule=True,
                    atelier={"base": self.base, "curseurs": c, "format": self._format,
                             "nombres": nombres_atelier(self._fond, c)})
        self._sortie = sortie_atelier(self.plan, self._format)
        self.save_btn.setEnabled(False)
        self.save_btn.setText(tr("Enregistrement…"))
        self.apres.setVisible(False)
        self.progres.setValue(0)
        self.progres.setVisible(True)
        self._dire(tr("Siril refait le travail sur l'image entière…"), GRIS)
        self._worker = ProcessingWorker(self.principal.siril, [t], False)
        self.principal._worker = self._worker          # le bouton « Lancer » attend son tour
        self.principal._maj_bouton()
        self._worker.sig_log.connect(self.principal._append_log)
        self._worker.sig_phase.connect(lambda texte: self._dire(texte + "…", GRIS))
        self._worker.sig_progress.connect(lambda fait, total: (self.progres.setMaximum(max(total, 1)),
                                                              self.progres.setValue(fait)))
        self._worker.sig_done.connect(self._fini)
        self._worker.start()

    def _fini(self, bilan):
        self._worker.wait()
        self._worker = None
        self.principal._worker = None
        self.principal._maj_bouton()
        self.save_btn.setEnabled(True)
        self.save_btn.setText(tr("💾   Enregistrer"))
        self.progres.setVisible(False)
        reussis = bilan.reussis
        if reussis and self._sortie.is_file():
            poids = self._sortie.stat().st_size / 1e6
            avertis = reussis[0].avertissements
            self._dire(tr("✅  Enregistré : {} ({} Mo)").format(self._sortie.name, format(poids, ".0f"))
                       + ("\n⚠  " + "\n⚠  ".join(avertis) if avertis else ""),
                       ORANGE if avertis else VERT)
            self.apres.setVisible(True)
            self._annoncer(tr("✅  Image enregistrée — {}").format(self._sortie.name))
        else:
            erreur = (bilan.resultats[0].erreur if bilan.resultats else "") or bilan.connexion_perdue \
                or tr("le fichier n'a pas été écrit")
            self._dire(tr("❌  L'enregistrement a échoué : {}").format(erreur), ROUGE)
            if bilan.connexion_perdue:
                self.principal.connected = False

    def _dire(self, texte, couleur):
        self.etat_lbl.setText(texte)
        self.etat_lbl.setStyleSheet(f"color:{couleur};")
        self.etat_lbl.setVisible(bool(texte))

    def _annoncer(self, texte):
        """Le message qui monte en bas de l'image, reste 3 secondes, puis s'efface."""
        self.toast.setText(texte)
        self.toast.adjustSize()
        largeur, hauteur = self.toast.width() + 36, 44
        x = self.vue.x() + (self.vue.width() - largeur) // 2
        y = self.vue.geometry().bottom() - hauteur - 26
        self.toast.setGeometry(x, y + 30, largeur, hauteur)
        self.toast.setVisible(True)
        self.toast.raise_()
        self._monte = QPropertyAnimation(self.toast, b"pos", self)
        self._monte.setDuration(420)
        self._monte.setEndValue(QPoint(x, y))
        self._monte.setEasingCurve(QEasingCurve.Type.OutBack)
        self._fondu = QPropertyAnimation(self._toast_effet, b"opacity", self)
        self._fondu.setDuration(300)
        self._fondu.setStartValue(0.0)
        self._fondu.setEndValue(1.0)
        self._monte.start()
        self._fondu.start()
        QTimer.singleShot(3200, self._effacer_annonce)

    def _effacer_annonce(self):
        self._fondu = QPropertyAnimation(self._toast_effet, b"opacity", self)
        self._fondu.setDuration(500)
        self._fondu.setEndValue(0.0)
        self._fondu.finished.connect(lambda: self.toast.setVisible(False))
        self._fondu.start()

    def closeEvent(self, event):
        if self._worker is not None:
            self._dire(tr("Un instant : l'enregistrement se termine…"), ORANGE)
            event.ignore()
            return
        garder_curseurs(self.plan, self._lire())
        if self._chargeur.isRunning():
            self._chargeur.wait(8000)
        self.principal._atelier = None
        event.accept()


class OscStudioWindow(QWidget):

    def __init__(self):
        super().__init__()
        self.setObjectName("window")
        self.setWindowTitle("OSC Studio — Siril")
        self.setMinimumSize(760, 820)

        self.siril = None
        self.connected = False
        self.menus = {}               # ("empilement" | "finition", clé du réglage) -> QComboBox
        self._choix = {}              # clé du pipeline -> {"empilement": {...}, "finition": {...}}
        self.cartes = []              # une CarteCible par série de la nuit
        self._worker = None
        self._pipeline_affiche = PIPELINES[0].key
        self._inventaire = None
        self._dernier_resultat = None  # (nuit, nom) de la dernière image réussie
        self._dernier_plan = None
        self._atelier = None           # la fenêtre de l'atelier, quand elle est ouverte

        self._build_ui()
        self.setStyleSheet(self._stylesheet())
        self._connect_to_siril()
        self._apply_settings(self._load_settings())
        self._rebuild_steps()
        self._analyser_dossier()

    # =====================================================================
    #  Construction
    # =====================================================================
    def _carte(self, numero, titre):
        box = QFrame()
        box.setObjectName("carte")
        lay = QVBoxLayout(box)
        lay.setContentsMargins(16, 14, 16, 16)
        lay.setSpacing(10)
        entete = QHBoxLayout()
        pastille = QLabel(str(numero))
        pastille.setObjectName("pastille")
        pastille.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pastille.setFixedSize(26, 26)
        entete.addWidget(pastille)
        t = QLabel(titre)
        t.setObjectName("carteTitreSection")
        entete.addWidget(t, 1)
        lay.addLayout(entete)
        return box, lay, entete

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ---------------- En-tête -------------------------------------------
        header = QWidget()
        header.setObjectName("header")
        hlay = QHBoxLayout(header)
        hlay.setContentsMargins(22, 14, 22, 14)
        tb = QVBoxLayout()
        tb.setSpacing(0)
        title = QLabel("🔭  OSC Studio")
        title.setObjectName("title")
        subtitle = QLabel(tr("De la nuit N.I.N.A. à l'image finie — Siril 1.4"))
        subtitle.setObjectName("subtitle")
        tb.addWidget(title)
        tb.addWidget(subtitle)
        hlay.addLayout(tb)
        hlay.addStretch(1)
        self.conn_lbl = QLabel(tr("●  Connexion…"))
        self.conn_lbl.setObjectName("conn")
        hlay.addWidget(self.conn_lbl)
        # Le bouton montre la langue vers laquelle on peut passer
        self._langue_voulue = LANGUE
        self.langue_btn = QPushButton("English" if LANGUE == "fr" else "Français")
        self.langue_btn.setObjectName("ghost")
        self.langue_btn.setToolTip("Switch OSC Studio to English" if LANGUE == "fr"
                                   else "Passer OSC Studio en français")
        self.langue_btn.clicked.connect(self._changer_langue)
        hlay.addWidget(self.langue_btn)
        aide = QPushButton(tr("Aide"))
        aide.setObjectName("ghost")
        aide.clicked.connect(self.show_about)
        hlay.addWidget(aide)
        root.addWidget(header)

        scroll = QScrollArea()
        scroll.setObjectName("scroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        content = QWidget()
        content.setObjectName("content")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(20, 18, 20, 20)
        layout.setSpacing(14)

        # ---------------- ① La nuit -----------------------------------------
        carte, lay, entete = self._carte(1, tr("La nuit"))
        self.nuit_btn = QPushButton(tr("📅  Dernière nuit"))
        self.nuit_btn.setObjectName("ghost")
        self.nuit_btn.setToolTip(tr("Le dossier daté le plus récent, à côté de celui-ci"))
        self.nuit_btn.clicked.connect(self._derniere_nuit)
        entete.addWidget(self.nuit_btn)

        row = QHBoxLayout()
        self.dir_edit = QLineEdit()
        self.dir_edit.setPlaceholderText(tr("Le dossier daté écrit par N.I.N.A. — ex. Astro/2026-09-23"))
        self.dir_edit.editingFinished.connect(self._analyser_dossier)
        row.addWidget(self.dir_edit, 1)
        self.browse_btn = QPushButton(tr("Parcourir…"))
        self.browse_btn.setObjectName("ghost")
        self.browse_btn.clicked.connect(self._choose_dir)
        row.addWidget(self.browse_btn)
        lay.addLayout(row)

        tuiles = QHBoxLayout()
        tuiles.setSpacing(10)
        self.tuiles = {
            "lights": Tuile("📷", "Photos"),
            "darks": Tuile("🌡", "Darks"),
            "flats": Tuile("☀", "Flats"),
            "biases": Tuile("⚫", "Bias"),
        }
        for t in self.tuiles.values():
            tuiles.addWidget(t, 1)
        lay.addLayout(tuiles)
        self.biblio_lbl = QLabel("")
        self.biblio_lbl.setObjectName("sectionHint")
        self.biblio_lbl.setWordWrap(True)
        lay.addWidget(self.biblio_lbl)
        layout.addWidget(carte)

        # ---------------- ② Les cibles --------------------------------------
        carte, lay, _ = self._carte(2, tr("Les cibles de la nuit"))
        self.cibles_hint = QLabel("")
        self.cibles_hint.setObjectName("sectionHint")
        self.cibles_hint.setWordWrap(True)
        lay.addWidget(self.cibles_hint)
        self.cibles_layout = QVBoxLayout()
        self.cibles_layout.setSpacing(8)
        lay.addLayout(self.cibles_layout)
        self.temp_check = QCheckBox(tr("Écarter les photos prises pendant le refroidissement"))
        self.temp_check.setChecked(True)
        self.temp_check.toggled.connect(self._analyser_dossier)
        lay.addWidget(self.temp_check)
        layout.addWidget(carte)

        # ---------------- ③ L'empilement ------------------------------------
        carte, lay, entete = self._carte(3, tr("L'empilement"))
        self.empile_etat = QLabel("")
        self.empile_etat.setObjectName("pilule")
        entete.addWidget(self.empile_etat)
        sous = QLabel(tr("Long (plusieurs minutes), mais à faire une seule fois : il additionne tes photos."))
        sous.setObjectName("sectionHint")
        sous.setWordWrap(True)
        lay.addWidget(sous)
        ligne = QHBoxLayout()
        ligne.setSpacing(10)
        nom = QLabel(tr("Type de cible"))
        nom.setObjectName("reglageNom")
        nom.setFixedWidth(LARGEUR_NOM)
        ligne.addWidget(nom)
        self.pipeline_combo = QComboBox()
        for p in PIPELINES:
            self.pipeline_combo.addItem(p.label)
        self.pipeline_combo.currentIndexChanged.connect(self._rebuild_steps)
        ligne.addWidget(self.pipeline_combo, 1)
        lay.addLayout(ligne)
        self.pipe_desc = QLabel("")
        self.pipe_desc.setObjectName("aide")
        self.pipe_desc.setWordWrap(True)
        lay.addWidget(self.pipe_desc)
        # Un menu par réglage du pipeline choisi (fabriqués dans _rebuild_steps)
        self.empile_layout = QVBoxLayout()
        self.empile_layout.setSpacing(6)
        lay.addLayout(self.empile_layout)
        self.aide_empile = QLabel(AIDE_VIDE)
        self.aide_empile.setObjectName("aide")
        self.aide_empile.setWordWrap(True)
        self.aide_empile.setMinimumHeight(38)
        lay.addWidget(self.aide_empile)
        self.redo_check = QCheckBox(tr("Tout réempiler, même si l'empilement est déjà fait"))
        self.redo_check.setChecked(False)
        self.redo_check.toggled.connect(self._maj_bouton)
        lay.addWidget(self.redo_check)
        self.clean_check = QCheckBox(tr("Supprimer les fichiers intermédiaires à la fin (des dizaines de Go)"))
        self.clean_check.setChecked(True)
        lay.addWidget(self.clean_check)
        layout.addWidget(carte)

        # ---------------- ④ La finition -------------------------------------
        carte, lay, _ = self._carte(4, tr("La finition"))
        sous = QLabel(tr("Rapide (quelques secondes) : change un choix, relance, compare — "
                      "autant de fois que tu veux, sans réempiler."))
        sous.setObjectName("sectionHint")
        sous.setWordWrap(True)
        lay.addWidget(sous)
        self.finition_layout = QVBoxLayout()
        self.finition_layout.setSpacing(6)
        lay.addLayout(self.finition_layout)
        self.aide_finition = QLabel(AIDE_VIDE)
        self.aide_finition.setObjectName("aide")
        self.aide_finition.setWordWrap(True)
        self.aide_finition.setMinimumHeight(54)
        lay.addWidget(self.aide_finition)
        layout.addWidget(carte)

        # ---------------- Lancer --------------------------------------------
        # Dans un pied de fenêtre FIXE, hors de la zone qui défile : le bouton
        # et l'avancement restent visibles quels que soient les réglages affichés.
        pied = QWidget()
        pied.setObjectName("pied")
        pied_lay = QVBoxLayout(pied)
        pied_lay.setContentsMargins(20, 12, 20, 14)
        pied_lay.setSpacing(8)
        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)
        self.run_btn = QPushButton(tr("🚀   Lancer le traitement"))
        self.run_btn.setObjectName("primary")
        self.run_btn.clicked.connect(self.on_run)
        btn_row.addWidget(self.run_btn, 1)
        self.stop_btn = QPushButton(tr("Arrêter"))
        self.stop_btn.setObjectName("danger")
        self.stop_btn.clicked.connect(self.on_stop)
        self.stop_btn.setEnabled(False)
        btn_row.addWidget(self.stop_btn)
        pied_lay.addLayout(btn_row)

        self.phase_lbl = QLabel("")
        self.phase_lbl.setObjectName("phase")
        self.phase_lbl.setWordWrap(True)
        self.phase_lbl.setVisible(False)
        pied_lay.addWidget(self.phase_lbl)
        self.progress = QProgressBar()
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(10)
        pied_lay.addWidget(self.progress)

        # ---------------- Résultat (caché tant qu'il n'y en a pas) ----------
        self.resultat = QFrame()
        self.resultat.setObjectName("carte")
        rlay = QVBoxLayout(self.resultat)
        rlay.setContentsMargins(16, 14, 16, 16)
        rlay.setSpacing(10)
        self.resultat_titre = QLabel(tr("✨  Résultat"))
        self.resultat_titre.setObjectName("carteTitreSection")
        rlay.addWidget(self.resultat_titre)
        self.resultat_alerte = QLabel("")
        self.resultat_alerte.setObjectName("alerte")
        self.resultat_alerte.setWordWrap(True)
        self.resultat_alerte.setVisible(False)
        rlay.addWidget(self.resultat_alerte)
        self.preview_lbl = QLabel()
        self.preview_lbl.setObjectName("preview")
        self.preview_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        rlay.addWidget(self.preview_lbl)
        self.resultat_resume = QLabel("")
        self.resultat_resume.setObjectName("sectionHint")
        self.resultat_resume.setWordWrap(True)
        rlay.addWidget(self.resultat_resume)
        rbtn = QHBoxLayout()
        self.ouvrir_image_btn = QPushButton(tr("Ouvrir l'image"))
        self.ouvrir_image_btn.clicked.connect(self._ouvrir_image)
        rbtn.addWidget(self.ouvrir_image_btn)
        self.ouvrir_dossier_btn = QPushButton(tr("Ouvrir le dossier"))
        self.ouvrir_dossier_btn.setObjectName("ghost")
        self.ouvrir_dossier_btn.clicked.connect(self._ouvrir_dossier)
        rbtn.addWidget(self.ouvrir_dossier_btn)
        rbtn.addStretch(1)
        self.atelier_btn = QPushButton(tr("🎨  Affiner dans l'atelier"))
        self.atelier_btn.setToolTip(tr("Régler la finition avec des curseurs, en voyant l'image changer"))
        self.atelier_btn.clicked.connect(lambda: self._dernier_plan and self._ouvrir_atelier(self._dernier_plan))
        rbtn.addWidget(self.atelier_btn)
        rlay.addLayout(rbtn)
        self.resultat.setVisible(False)
        layout.addWidget(self.resultat)

        # ---------------- Journal (replié) ----------------------------------
        self.journal_btn = QPushButton(tr("▸  Journal détaillé"))
        self.journal_btn.setObjectName("lien")
        self.journal_btn.setCheckable(True)
        self.journal_btn.toggled.connect(self._basculer_journal)
        layout.addWidget(self.journal_btn, 0, Qt.AlignmentFlag.AlignLeft)
        self.log_view = QTextEdit()
        self.log_view.setObjectName("logView")
        self.log_view.setReadOnly(True)
        self.log_view.setMinimumHeight(160)
        self.log_view.setVisible(False)
        layout.addWidget(self.log_view)

        layout.addStretch(1)
        scroll.setWidget(content)
        self.scroll = scroll
        root.addWidget(scroll, 1)
        root.addWidget(pied)

    def _basculer_journal(self, visible):
        self.log_view.setVisible(visible)
        self.journal_btn.setText(("▾" if visible else "▸") + tr("  Journal détaillé"))

    # =====================================================================
    #  Thème
    # =====================================================================
    def _stylesheet(self):
        return f"""
        QWidget#window, QScrollArea#scroll, QWidget#content {{ background-color: #0f1117; }}
        QWidget {{ color: #dfe3ee; font-size: 10.5pt; }}

        QWidget#header {{ background-color: #14161f; border-bottom: 1px solid #242838; }}
        QWidget#pied {{ background-color: #14161f; border-top: 1px solid #242838; }}
        QLabel#title {{ font-size: 19pt; font-weight: 800; color: #f4f6fc; }}
        QLabel#subtitle {{ color: {GRIS}; font-size: 9.5pt; }}
        QLabel#conn {{ font-weight: 600; color: {GRIS}; }}
        QLabel#sectionHint {{ color: {GRIS}; }}
        QLabel#phase {{ color: #cfd5e6; font-weight: 600; }}
        QLabel#reglageNom {{ color: #cfd5e6; }}
        QLabel#aide {{ color: #9aa3ba; font-size: 9.5pt; padding: 2px 0 2px 2px; }}
        QLabel#pilule {{ border-radius: 10px; padding: 2px 10px; font-size: 9pt; font-weight: 600; }}
        QLabel#alerte {{
            color: #ffd9a8; background-color: #3a2a14; border: 1px solid {ORANGE};
            border-radius: 8px; padding: 8px 10px;
        }}

        QFrame#carte {{
            background-color: #171a24;
            border: 1px solid #262a38;
            border-radius: 12px;
        }}
        QLabel#pastille {{
            background-color: {ACCENT}; color: white; border-radius: 13px;
            font-weight: 800; font-size: 10pt;
        }}
        QLabel#carteTitreSection {{ font-size: 12.5pt; font-weight: 700; color: #f0f2f8; }}

        QFrame#tuile {{
            background-color: #10131b;
            border: 1px solid #262a38;
            border-radius: 10px;
        }}
        QLabel#tuileChiffre {{ font-size: 20pt; font-weight: 800; color: #f4f6fc; }}
        QLabel#tuileTitre {{ color: #aab2ca; font-weight: 600; }}
        QLabel#tuileEtat {{ font-size: 9pt; }}

        QFrame#carteCible {{
            background-color: #10131b;
            border: 1px solid #2a3145;
            border-radius: 10px;
        }}
        QCheckBox#carteTitre {{ font-size: 12pt; font-weight: 700; color: #f4f6fc; }}
        QLabel#carteInfo {{ color: #aab2ca; }}
        QLabel#carteSortie {{ color: #6a7185; font-family: Consolas, Menlo, monospace; font-size: 9pt; }}

        QLineEdit, QComboBox {{
            background-color: #0c0f16;
            border: 1px solid #2a3145;
            border-radius: 8px;
            padding: 8px 10px;
            color: #e6e9f2;
            selection-background-color: {ACCENT};
        }}
        QLineEdit:focus, QComboBox:focus {{ border-color: {ACCENT}; }}
        QLineEdit:disabled {{ color: #6a7185; background-color: #12151d; }}
        QComboBox::drop-down {{ border: none; width: 22px; }}
        QComboBox QAbstractItemView {{
            background-color: #171a24; border: 1px solid #2a3145;
            selection-background-color: {ACCENT}; color: #e6e9f2; outline: none; padding: 4px;
        }}

        QCheckBox {{ spacing: 8px; padding: 3px 0; color: #dfe3ee; }}
        QCheckBox:disabled {{ color: #6a7185; }}

        QPushButton {{
            background-color: #232838; color: #e6e9f2;
            border: 1px solid #323a4f; border-radius: 8px; padding: 8px 14px;
        }}
        QPushButton:hover {{ background-color: #2b3145; border-color: #3e475f; }}
        QPushButton:pressed {{ background-color: #1d2231; }}
        QPushButton:disabled {{ color: #6a7185; background-color: #191d28; border-color: #252a38; }}
        QPushButton#primary {{
            background-color: {ACCENT}; border: none; color: #ffffff;
            font-weight: 700; font-size: 12pt; padding: 14px 18px; border-radius: 10px;
        }}
        QPushButton#primary:hover {{ background-color: #6f7dff; }}
        QPushButton#primary:pressed {{ background-color: #4a5ae6; }}
        QPushButton#primary:disabled {{ background-color: #2b3150; color: #8a90ad; }}
        QPushButton#danger {{ background-color: transparent; border: 1px solid #7a2f2f; color: #ff8a7a; }}
        QPushButton#danger:hover {{ background-color: #3a1f22; }}
        QPushButton#danger:disabled {{ color: #5a5560; border-color: #2a2230; }}
        QPushButton#ghost {{
            background-color: transparent; border: 1px solid #323a4f; color: #cfd5e6; padding: 6px 14px;
        }}
        QPushButton#ghost:hover {{ background-color: #20263a; border-color: #3e475f; }}
        QPushButton#lien {{ background: transparent; border: none; color: {GRIS}; padding: 2px 0; }}
        QPushButton#lien:hover {{ color: #cfd5e6; }}

        QProgressBar {{ background-color: #0c0f16; border: none; border-radius: 5px; }}
        QProgressBar::chunk {{ background-color: {ACCENT}; border-radius: 5px; }}

        QLabel#preview {{ border-radius: 8px; background-color: #0b0e14; padding: 6px; }}

        QLabel#curseurNom {{ font-weight: 700; color: #f0f2f8; }}
        QLabel#curseurValeur {{ color: #aab4ff; font-weight: 700; }}
        QLabel#curseurAide {{ color: #8a92a8; font-size: 9pt; }}
        QSlider::groove:horizontal {{ height: 6px; border-radius: 3px; background: #232838; }}
        QSlider::sub-page:horizontal {{
            border-radius: 3px;
            background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #3b47c9, stop:1 #8f9bff);
        }}
        QSlider::handle:horizontal {{
            width: 16px; height: 16px; margin: -6px 0; border-radius: 9px;
            background: #f4f6fc; border: 2px solid {ACCENT};
        }}
        QSlider::handle:horizontal:hover {{ background: #ffffff; border: 2px solid #aab4ff; }}
        QSlider::handle:horizontal:pressed {{ background: {ACCENT}; border: 2px solid #ffffff; }}
        QPushButton#puce {{
            background-color: #10131b; border: 1px solid #323a4f; border-radius: 15px; padding: 6px 10px;
        }}
        QPushButton#puce:hover {{ border-color: {ACCENT}; color: #ffffff; background-color: #1b2040; }}
        QPushButton#puce:pressed {{ background-color: {ACCENT}; }}
        QPushButton#segment {{
            background-color: #10131b; border: 1px solid #323a4f; border-radius: 0; padding: 8px 6px;
            font-weight: 700;
        }}
        QPushButton#segment[place="gauche"] {{ border-top-left-radius: 8px; border-bottom-left-radius: 8px; }}
        QPushButton#segment[place="droite"] {{ border-top-right-radius: 8px; border-bottom-right-radius: 8px; }}
        QPushButton#segment:hover {{ background-color: #1b2040; }}
        QPushButton#segment:checked {{ background-color: {ACCENT}; border-color: {ACCENT}; color: #ffffff; }}
        QLabel#toast {{
            background-color: #1c2a1f; color: #d9f5e0; border: 1px solid {VERT};
            border-radius: 22px; font-weight: 700; padding: 0 6px;
        }}
        QTextEdit#logView {{
            background-color: #0b0e14; border: 1px solid #232a3b; border-radius: 8px;
            color: #b9c0d4; font-family: Consolas, Menlo, monospace; font-size: 9pt; padding: 6px;
        }}

        QDialog, QMessageBox {{ background-color: #12141c; }}
        QTextBrowser {{ background-color: #0b0e14; border: 1px solid #232a3b; border-radius: 8px; padding: 6px; }}

        QScrollBar:vertical {{ background: transparent; width: 12px; margin: 2px; }}
        QScrollBar::handle:vertical {{ background: #2c3346; border-radius: 6px; min-height: 30px; }}
        QScrollBar::handle:vertical:hover {{ background: #3a445e; }}
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
        QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
        """

    # =====================================================================
    #  Pipeline et réglages
    # =====================================================================
    def _current_pipeline(self):
        return PIPELINES[self.pipeline_combo.currentIndex()]

    def _choix_du_pipeline(self, pipeline=None):
        """Les choix mémorisés pour un pipeline (complétés par les choix par défaut)."""
        pipeline = pipeline or self._current_pipeline()
        memo = self._choix.get(pipeline.key) or {}
        return {"empilement": pipeline.completer(memo.get("empilement"), pipeline.empilement),
                "finition": pipeline.completer(memo.get("finition"), pipeline.finition)}

    def _lire_menus(self):
        """Recopie dans self._choix ce que montrent les menus du pipeline affiché."""
        if not self.menus:
            return
        choix = {"empilement": {}, "finition": {}}
        for (groupe, cle), menu in self.menus.items():
            choix[groupe][cle] = menu.currentData()
        self._choix[self._pipeline_affiche] = choix

    def _rebuild_steps(self):
        """Fabrique un menu déroulant par réglage du pipeline choisi."""
        self._lire_menus()                       # garder les choix du pipeline qu'on quitte
        pipeline = self._current_pipeline()
        self.pipe_desc.setText(pipeline.description)

        def vider(layout):
            while layout.count():
                item = layout.takeAt(0)
                if item.widget() is not None:
                    item.widget().deleteLater()
                elif item.layout() is not None:
                    vider(item.layout())
        vider(self.empile_layout)
        vider(self.finition_layout)
        self.aide_empile.setText(AIDE_VIDE)
        self.aide_finition.setText(AIDE_VIDE)

        self.menus = {}
        self._pipeline_affiche = pipeline.key
        choix = self._choix_du_pipeline(pipeline)
        for groupe, layout, aide, reglages in (
                ("empilement", self.empile_layout, self.aide_empile, pipeline.empilement),
                ("finition", self.finition_layout, self.aide_finition, pipeline.finition)):
            for r in reglages:
                ligne = QHBoxLayout()
                ligne.setSpacing(10)
                nom = QLabel(r.libelle)
                nom.setObjectName("reglageNom")
                nom.setFixedWidth(LARGEUR_NOM)
                menu = QComboBox()
                for c in r.choix:
                    menu.addItem(c.libelle, c.cle)
                menu.setCurrentIndex(max(0, menu.findData(choix[groupe][r.cle])))
                menu.currentIndexChanged.connect(self._maj_bouton)
                # L'aide du réglage s'affiche sous la liste quand on le survole
                # ou qu'on y entre au clavier (voir eventFilter).
                for w in (nom, menu):
                    w._aide = (aide, f"💡  {r.libelle} — {r.aide}")
                    w.installEventFilter(self)
                ligne.addWidget(nom)
                ligne.addWidget(menu, 1)
                layout.addLayout(ligne)
                self.menus[(groupe, r.cle)] = menu
        self._maj_bouton()

    def eventFilter(self, objet, evenement):
        """Affiche l'aide d'un réglage quand la souris (ou le clavier) arrive dessus."""
        if evenement.type() in (QEvent.Type.Enter, QEvent.Type.FocusIn):
            cible = getattr(objet, "_aide", None)
            if cible is not None:
                cible[0].setText(cible[1])
        return super().eventFilter(objet, evenement)

    def _load_settings(self):
        try:
            return json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
        except Exception:
            return {}

    def _apply_settings(self, data):
        try:
            choix = data.get("choix")
            if isinstance(choix, dict):
                self._choix = {k: v for k, v in choix.items() if isinstance(v, dict)}
            idx = int(data.get("pipeline_index", 0))
            # Réglages d'avant la 0.4.0 : des cases cochées ou non. Une case
            # décochée devient le choix « ne rien faire » du réglage équivalent.
            anciens = data.get("steps")
            if isinstance(anciens, dict) and not self._choix and 0 <= idx < len(PIPELINES):
                traduction = {"gradient": ("gradient", "aucun"), "color": ("couleurs", "aucune"),
                              "green": ("vert", "non"), "stretch": ("etirement", "aucun")}
                finition = {traduction[k][0]: traduction[k][1]
                            for k, coche in anciens.items() if k in traduction and not coche}
                self._choix[PIPELINES[idx].key] = {"finition": finition}
            if 0 <= idx < self.pipeline_combo.count():
                self.pipeline_combo.blockSignals(True)
                self.pipeline_combo.setCurrentIndex(idx)
                self.pipeline_combo.blockSignals(False)
            self.temp_check.blockSignals(True)
            self.temp_check.setChecked(bool(data.get("ecarter_temperature", True)))
            self.temp_check.blockSignals(False)
            self.clean_check.setChecked(bool(data.get("nettoyer", True)))
            self.dir_edit.setText(data.get("directory", "") or "")
        except Exception:
            pass

    def _gather_settings(self):
        self._lire_menus()
        return {
            "directory": self.dir_edit.text(),
            "pipeline_index": self.pipeline_combo.currentIndex(),
            "choix": self._choix,
            "ecarter_temperature": self.temp_check.isChecked(),
            "nettoyer": self.clean_check.isChecked(),
            "langue": self._langue_voulue,
        }

    def _changer_langue(self):
        """Enregistre l'autre langue ; elle s'applique au prochain lancement."""
        self._langue_voulue = "en" if self._langue_voulue == "fr" else "fr"
        self._save_settings()
        if self._langue_voulue == LANGUE:      # deuxième clic : on est revenu au point de départ
            self.langue_btn.setText("English" if LANGUE == "fr" else "Français")
            return
        self.langue_btn.setText("✓ English" if self._langue_voulue == "en" else "✓ Français")
        if self._langue_voulue == "en":
            QMessageBox.information(self, "Language",
                                    "English is saved.\nClose OSC Studio and start it again to apply it.")
        else:
            QMessageBox.information(self, "Langue",
                                    "Le français est enregistré.\nFerme OSC Studio et relance-le pour l'appliquer.")

    def _save_settings(self):
        try:
            SETTINGS_PATH.write_text(json.dumps(self._gather_settings(), indent=2), encoding="utf-8")
        except Exception:
            pass

    # =====================================================================
    #  La nuit
    # =====================================================================
    def _choose_dir(self):
        texte = self.dir_edit.text().strip()
        depart = str(Path(texte).parent) if texte else ""
        chosen = QFileDialog.getExistingDirectory(self, tr("Choisir le dossier de la nuit"), depart)
        if chosen:
            self.dir_edit.setText(chosen)
            self._analyser_dossier()

    def _derniere_nuit(self):
        texte = self.dir_edit.text().strip()
        if not texte:
            self._choose_dir()
            return
        actuel = Path(texte)
        # Le dossier choisi est une nuit -> on cherche à côté ; sinon dedans
        racine = actuel.parent if _NUIT_DATEE.match(actuel.name) else actuel
        nuit = derniere_nuit(racine)
        if nuit is None:
            QMessageBox.information(self, tr("Aucune nuit"),
                                    tr("Aucun dossier daté (AAAA-MM-JJ) avec des photos dans :\n{}").format(racine))
            return
        self.dir_edit.setText(str(nuit))
        self._analyser_dossier()

    def _vider_cartes(self):
        while self.cibles_layout.count():
            item = self.cibles_layout.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        self.cartes = []

    def _analyser_dossier(self):
        """Lit la nuit : compteurs, séries, et ce que chaque série aura."""
        self._vider_cartes()
        self._inventaire = None
        texte = self.dir_edit.text().strip()
        nuit = Path(texte) if texte else None
        for t in self.tuiles.values():
            t.regler(0, "", GRIS)
        if nuit is None or not nuit.is_dir():
            self.biblio_lbl.setText("")
            self.cibles_hint.setText(tr("Choisis d'abord le dossier de la nuit.") if not texte
                                     else tr("✗ Dossier introuvable."))
            self._maj_bouton()
            return

        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            inv = inventorier(nuit)
        finally:
            QApplication.restoreOverrideCursor()
        self._inventaire = inv
        n = {g: len(v) for g, v in inv.photos.items()}

        self.tuiles["lights"].regler(n["lights"], tr("prêtes") if n["lights"] else tr("dossier LIGHT vide ou absent"),
                                     VERT if n["lights"] else ROUGE)
        self.tuiles["darks"].regler(n["darks"], tr("de cette nuit") if n["darks"] else tr("bibliothèque ou sans"),
                                    VERT if n["darks"] else ORANGE)
        self.tuiles["flats"].regler(n["flats"], tr("vignettage corrigé") if n["flats"] else tr("vignettage non corrigé"),
                                    VERT if n["flats"] else ORANGE)
        nb_bias = n["biases"] + n["darkflats"]
        self.tuiles["biases"].regler(nb_bias, tr("pour les flats") if nb_bias
                                     else (tr("synthétique si possible") if n["flats"] else tr("pas nécessaire")),
                                     VERT if nb_bias else GRIS)
        biblio = bibliotheque(nuit)
        masters = sorted(biblio.glob("MasterDark_*")) if biblio.is_dir() else []
        self.biblio_lbl.setText(
            tr("📚  Bibliothèque de darks : {} master(s) ").format(len(masters))
            + (f"({', '.join(m.stem.replace('MasterDark_', '') for m in masters[:4])}"
               + ("…" if len(masters) > 4 else "") + ")" if masters else tr("— se remplit toute seule"))
            + f"   ·   {biblio}")

        groupes = grouper(inv.photos["lights"], self.temp_check.isChecked(),
                          sanitize_name(nuit.name, "Cible"))
        noms = set()
        for i, g in enumerate(groupes):
            plan = preparer_plan(inv, g, noms)
            # Par défaut : la plus grosse série (les petites sont souvent des essais)
            carte = CarteCible(plan, i == 0, self._maj_bouton, self._ouvrir_atelier)
            self.cartes.append(carte)
            self.cibles_layout.addWidget(carte)
        self.cibles_hint.setText(
            tr("Aucune photo dans LIGHT.") if not groupes else
            tr("{} série(s) trouvée(s) — une série = même cible, même pose, même gain.").format(len(groupes)))
        self._maj_bouton()

    def _travail(self, plan):
        """La série, avec les choix affichés. Finition seule si son empilement
        est déjà fait avec ces mêmes choix (et qu'on ne demande pas de le refaire)."""
        self._lire_menus()
        choix = self._choix_du_pipeline()
        t = Travail(plan, self._current_pipeline(), choix["empilement"], choix["finition"])
        t.finition_seule = empilement_fait(t) and not self.redo_check.isChecked()
        return t

    def _travaux_coches(self):
        return [self._travail(c.plan) for c in self.cartes if c.case.isChecked()]

    def _maj_bouton(self, *_):
        if not hasattr(self, "run_btn") or not self.menus:
            return                                   # fenêtre en cours de construction
        for c in self.cartes:
            c.montrer_etat(self._travail(c.plan).finition_seule)
        travaux = self._travaux_coches()
        nb = len(travaux)
        self.run_btn.setEnabled(nb > 0 and self.connected and self._worker is None)
        deja = sum(1 for t in travaux if t.finition_seule)
        if not nb:
            self.empile_etat.setText("")
        elif deja == nb:
            self.empile_etat.setText(tr("✓  Déjà fait — rien à refaire"))
            self.empile_etat.setStyleSheet(f"color:{VERT}; border:1px solid {VERT};")
        else:
            self.empile_etat.setText(tr("À faire") if not deja else tr("À faire pour {} série(s) sur {}").format(nb - deja, nb))
            self.empile_etat.setStyleSheet(f"color:{ORANGE}; border:1px solid {ORANGE};")
        self.empile_etat.setVisible(bool(nb))
        if self._worker is None:
            if nb and deja == nb:
                texte = tr("✨   Refaire la finition  (quelques secondes)")
            elif nb:
                texte = tr("🚀   Empiler puis finir  (plusieurs minutes)")
            else:
                texte = tr("🚀   Lancer le traitement")
            self.run_btn.setText(texte + (tr("  — {} séries").format(nb) if nb > 1 else ""))

    # =====================================================================
    #  Siril
    # =====================================================================
    def _connect_to_siril(self):
        try:
            self.siril = s.SirilInterface()
            self.siril.connect()
            self.connected = True
            self.conn_lbl.setText(tr("●  Siril connecté"))
            self.conn_lbl.setStyleSheet(f"color:{VERT};")
        except SirilConnectionError as e:
            self.connected = False
            self.conn_lbl.setText(tr("●  Siril non connecté"))
            self.conn_lbl.setStyleSheet(f"color:{ROUGE};")
            QMessageBox.critical(
                self, tr("Connexion impossible"),
                tr("Impossible de se connecter à Siril :\n{}\n\nLance ce script depuis le menu Scripts > Scripts Python de Siril.").format(e))

    def _set_controls_enabled(self, enabled):
        for w in (self.pipeline_combo, self.dir_edit, self.browse_btn, self.nuit_btn,
                  self.temp_check, self.clean_check, self.redo_check, *self.menus.values(),
                  *(c.case for c in self.cartes)):
            w.setEnabled(enabled)

    # =====================================================================
    #  Lancement
    # =====================================================================
    def on_run(self):
        if not self.connected or self._worker is not None:
            return
        travaux = self._travaux_coches()
        if not travaux:
            return

        self._set_controls_enabled(False)
        self.run_btn.setEnabled(False)
        self.run_btn.setText(tr("Traitement en cours…"))
        self.stop_btn.setEnabled(True)
        self.log_view.clear()
        self.progress.setValue(0)
        self.resultat.setVisible(False)
        self._save_settings()
        for t in travaux:
            p = t.plan
            self._append_log(f"{p.nom} : {len(p.groupe.photos)} photos — " + " · ".join(p.notes))
            if t.finition_seule:
                self._append_log(tr("{} : empilement déjà fait → finition seule").format(p.nom))
            else:
                self._append_log(f"{p.nom} : empilement — " + " · ".join(
                    f"{r.libelle} : {r.libelle_de(t.empilement[r.cle])}" for r in t.pipeline.empilement))
            self._append_log(f"{p.nom} : finition — " + " · ".join(
                f"{r.libelle} : {r.libelle_de(t.finition[r.cle])}" for r in t.pipeline.finition))

        self._worker = ProcessingWorker(self.siril, travaux, self.clean_check.isChecked())
        self._worker.sig_log.connect(self._append_log)
        self._worker.sig_progress.connect(self._on_progress)
        self._worker.sig_phase.connect(self._dire)
        self._worker.sig_done.connect(self._on_done)
        self._worker.start()

    def on_stop(self):
        if self._worker is not None:
            self._worker.request_stop()
            self.stop_btn.setEnabled(False)
            self.stop_btn.setText(tr("Arrêt…"))
            self._dire(tr("Arrêt demandé — fin de la commande en cours…"))

    def _dire(self, texte):
        """Le message sous le bouton (caché quand il n'y a rien à dire)."""
        self.phase_lbl.setText(texte)
        self.phase_lbl.setVisible(bool(texte))

    def _append_log(self, msg):
        self.log_view.append(msg)

    def _on_progress(self, done, total):
        self.progress.setMaximum(max(total, 1))
        self.progress.setValue(done)

    def _on_done(self, bilan):
        if self._worker is not None:
            self._worker.wait()
        self._worker = None
        self._set_controls_enabled(True)
        self.stop_btn.setText(tr("Arrêter"))
        self.stop_btn.setEnabled(False)
        self.redo_check.setChecked(False)      # un réempilement forcé ne vaut qu'une fois
        nuit = bilan.resultats[0].travail.plan.nuit if bilan.resultats else None
        self._analyser_dossier()      # la bibliothèque a peut-être grossi

        reussis = bilan.reussis
        avertis = [f"{r.nom} — {a}" if len(bilan.resultats) > 1 else a
                   for r in reussis for a in r.avertissements]
        if reussis and nuit is not None:
            self._montrer_resultat(nuit, reussis, avertis)
        if bilan.connexion_perdue or (not bilan.resultats):
            self.connected = False
            self.conn_lbl.setText(tr("●  Siril non connecté"))
            self.conn_lbl.setStyleSheet(f"color:{ROUGE};")
            self._dire(tr("Connexion à Siril perdue."))
            QMessageBox.critical(self, tr("Connexion perdue"),
                                 bilan.connexion_perdue or tr("Siril ne répond plus."))
        elif bilan.arrete:
            self._dire(tr("Arrêté."))
        elif bilan.echecs:
            self._dire(tr("⚠  Terminé avec des erreurs — voir le journal détaillé."))
            self.journal_btn.setChecked(True)
            QMessageBox.critical(
                self, tr("Erreur de traitement"),
                (tr("Réussies : ") + ", ".join(r.nom for r in reussis) + "\n\n" if reussis else "")
                + tr("En échec :\n") + "\n".join(f"{r.nom} : {r.erreur}" for r in bilan.echecs))
        elif avertis:
            self._dire(tr("⚠  Terminé, avec ") + (tr("un filtre sauté") if len(avertis) == 1
                                   else tr("{} filtres sautés").format(len(avertis))) + tr(" — voir sous « Résultat »."))
        else:
            self._dire(tr("✅  Terminé : ") + ", ".join(
                f"{r.nom} ({r.duree / 60:.0f} min)" if r.duree >= 90 else f"{r.nom} ({r.duree:.0f} s)"
                for r in reussis))

    # =====================================================================
    #  Résultat
    # =====================================================================
    def _montrer_resultat(self, nuit: Path, reussis, avertis=()):
        dernier = reussis[-1]
        nom = dernier.nom
        self._dernier_resultat = (nuit, nom)
        self._dernier_plan = dernier.travail.plan
        self.resultat_titre.setText(f"✨  {nom}" + (f"  (+{len(reussis) - 1} autre(s))" if len(reussis) > 1 else ""))
        # Ce qui n'a PAS pu être appliqué, bien en vue au-dessus de l'image
        self.resultat_alerte.setText("⚠  " + "\n⚠  ".join(avertis))
        self.resultat_alerte.setVisible(bool(avertis))
        apercu = nuit / f"{nom}_preview.jpg"
        pix = QPixmap(str(apercu)) if apercu.is_file() else QPixmap()
        if not pix.isNull():
            largeur = max(self.resultat.width() - 44, 480)
            self.preview_lbl.setPixmap(pix.scaled(
                largeur, int(largeur * 0.68), Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation))
        else:
            self.preview_lbl.setText(tr("(pas d'aperçu)"))
        # La recette de cette image : pratique pour comparer deux essais
        t = dernier.travail
        recette = " · ".join(r.libelle_de(t.finition[r.cle]) if r.cle in ("gradient", "zoom")
                             else f"{r.libelle.lower()} : {r.libelle_de(t.finition[r.cle]).lower()}"
                             for r in t.pipeline.finition)
        duree = f"{dernier.duree / 60:.0f} min" if dernier.duree >= 90 else f"{dernier.duree:.0f} s"
        self.resultat_resume.setText(
            (tr("Finition seule") if t.finition_seule else tr("Empilement + finition")) + f" en {duree}  —  {recette}")
        self.resultat.setVisible(True)
        # Amener le résultat sous les yeux (il est en bas de la zone qui défile)
        QTimer.singleShot(80, lambda: self.scroll.ensureWidgetVisible(self.resultat, 0, 40))

    def _ouvrir_image(self):
        if self._dernier_resultat:
            nuit, nom = self._dernier_resultat
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(nuit / f"{nom}_processed.tif")))

    def _ouvrir_dossier(self):
        if self._dernier_resultat:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._dernier_resultat[0])))

    def _ouvrir_atelier(self, plan):
        """Ouvre l'atelier sur une série déjà empilée (une seule fenêtre à la fois)."""
        if self._worker is not None:
            return
        if self._atelier is not None:
            self._atelier.close()
            if self._atelier is not None:          # il a refusé de fermer (enregistrement en cours)
                self._atelier.raise_()
                return
        travail = self._travail(plan)
        base, calibree = image_de_depart(travail)
        if base is None:
            QMessageBox.information(self, tr("Atelier"),
                                    tr("Cette série n'est pas encore empilée : lance d'abord le traitement."))
            return
        self._atelier = AtelierWindow(self, travail, base, calibree)
        self._atelier.showMaximized()

    def closeEvent(self, event):
        if self._worker is not None and self._worker.isRunning():
            reply = QMessageBox.question(
                self, tr("Traitement en cours"),
                tr("Un traitement est en cours. L'arrêter et fermer la fenêtre ?"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
            if reply != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            self._worker.request_stop()
            self._worker.wait(5000)
        if self._atelier is not None:
            self._atelier.close()
        self._save_settings()
        event.accept()

    def show_about(self):
        html = f"""
        <style>
          body {{ color:#dfe3ee; font-family:'Segoe UI',Arial,sans-serif; line-height:1.5; }}
          h2 {{ color:#f4f6fc; }} h3 {{ color:#9aa8ff; margin-top:18px; }}
          code {{ background:#232838; color:#e6e9f2; padding:1px 5px; border-radius:4px; }}
          li {{ margin-bottom:5px; }}
        </style>
        <h2>OSC Studio {VERSION}</h2>
        <p>Choisis le <b>dossier de la nuit</b> écrit par N.I.N.A. (ex.
        <code>Astro/2026-09-23</code>). L'app lit chaque photo, retrouve les cibles
        et fait avec ce qu'il y a. <b>Seules les photos sont obligatoires.</b></p>

        <h3>Darks</h3>
        <p>Ceux de la nuit s'ils correspondent (même pose, gain, température). Sinon
        un master de la <b>bibliothèque</b> (<code>_Bibliotheque_Darks</code>, à côté
        de tes nuits). Chaque master fabriqué y est rangé : des darks faits
        <b>une fois</b> (bouchon + tissu noir, même réglages, même température)
        servent ensuite à toutes tes nuits.</p>

        <h3>Flats</h3>
        <p>Ils corrigent le vignettage (coins sombres) et les poussières. À faire
        <b>à la fin de la nuit sans toucher à la mise au point</b> : t-shirt blanc
        + écran de tablette, 20 à 30 photos, histogramme au milieu. Pas besoin de
        bias avec la SV405CC : un bias synthétique est calculé.</p>

        <h3>Deux temps : empilement, puis finition</h3>
        <p>L'<b>empilement</b> (plusieurs minutes) additionne tes photos et écrit
        <code>Cible.fit</code>. La <b>finition</b> (quelques secondes) part de ce
        fichier et applique les filtres choisis. Change un choix de finition et
        relance : l'app ne refait <b>que</b> la finition. Essaie, compare, recommence.</p>
        <ul>
          <li><b>Tri des photos</b> — écarte les moins nettes (vent, suivi, nuage).</li>
          <li><b>Bords de l'image</b> — recadre sur la zone vue par toutes les photos.</li>
          <li><b>Fond de ciel</b> — retire le voile de la pollution lumineuse.
              « Ciel de ville » pour un voile fort et irrégulier.</li>
          <li><b>Cadrage final</b> — zoom sur le centre : utile pour une galaxie
              prise avec un petit objectif.</li>
          <li><b>Luminosité</b> — plus l'étirement est fort, plus le fond et le
              bruit montent.</li>
          <li><b>Bruit</b>, <b>couleurs plus vives</b> — à doser à l'œil.</li>
        </ul>

        <h3>🎨 L'atelier : la finition aux curseurs</h3>
        <p>Une fois la série traitée, le bouton <b>Atelier</b> (sur la carte de la
        cible ou sous le résultat) ouvre l'image en grand avec des curseurs :
        luminosité, noir du ciel, contraste, couleurs, cadrage. L'image change
        <b>tout de suite</b> ; « Maintenir : avant / après » compare avec les
        réglages d'origine ; un double-clic sur un curseur le remet d'origine.
        <b>Enregistrer</b> fait refaire le travail par Siril sur l'image entière :
        <b>PNG 16 bits</b> (la meilleure qualité, sans perte), <b>JPG</b> (léger,
        pour partager) ou <b>TIFF 16 bits</b> (pour retoucher ailleurs) →
        <code>Cible_atelier.png</code>.</p>

        <h3>Couleurs</h3>
        <p>Le capteur est reconnu d'après la caméra (SV405CC → Sony IMX294) et le
        centre de la photo d'après la cible visée par N.I.N.A. Il faut Internet
        (catalogue Gaia) la <b>première</b> fois ; l'image calibrée est ensuite
        gardée de côté pour les finitions suivantes. Sans Internet, l'image sort
        quand même et l'app te prévient que les couleurs ne sont pas calibrées.</p>

        <h3>Ce qui sort</h3>
        <p><code>Cible.fit</code> (linéaire, à retraiter à la main) et
        <code>Cible_processed.tif</code> (fini), dans le dossier de la nuit. Tes
        photos d'origine ne sont jamais modifiées.</p>
        """
        if LANGUE == "en":
            html = html[:html.index("<h2>")] + AIDE_ANGLAIS.replace("@VERSION@", VERSION)
        dlg = QDialog(self)
        dlg.setWindowTitle(tr("Aide"))
        dlg.setMinimumSize(580, 560)
        lay = QVBoxLayout(dlg)
        browser = QTextBrowser()
        browser.setHtml(html)
        lay.addWidget(browser)
        fermer = QPushButton(tr("Fermer"))
        fermer.clicked.connect(dlg.accept)
        lay.addWidget(fermer)
        dlg.exec()


AIDE_ANGLAIS = """
        <h2>OSC Studio @VERSION@</h2>
        <p>Choose the <b>night folder</b> written by N.I.N.A. (e.g.
        <code>Astro/2026-09-23</code>). The app reads every frame, finds the targets
        and works with what is there. <b>Only the light frames are required.</b></p>

        <h3>Darks</h3>
        <p>Those of the night if they match (same exposure, gain, temperature).
        Otherwise a master from the <b>library</b> (<code>_Bibliotheque_Darks</code>,
        next to your nights). Every master that is built is stored there: darks shot
        <b>once</b> (cap on, dark cloth, same settings, same temperature) then serve
        all your nights.</p>

        <h3>Flats</h3>
        <p>They correct vignetting (dark corners) and dust. Shoot them
        <b>at the end of the night without touching the focus</b>: white t-shirt
        + tablet screen, 20 to 30 frames, histogram in the middle. No bias needed
        with the SV405CC: a synthetic bias is computed.</p>

        <h3>Two stages: stacking, then finishing</h3>
        <p><b>Stacking</b> (several minutes) adds your frames together and writes
        <code>Target.fit</code>. <b>Finishing</b> (a few seconds) starts from that
        file and applies the chosen filters. Change a finishing choice and run
        again: the app redoes <b>only</b> the finishing. Try, compare, repeat.</p>
        <ul>
          <li><b>Frame selection</b> — drops the least sharp frames (wind, tracking, cloud).</li>
          <li><b>Image edges</b> — crops to the area seen by every frame.</li>
          <li><b>Sky background</b> — removes the glow of light pollution.
              “City sky” for a strong, uneven glow.</li>
          <li><b>Final framing</b> — zoom on the centre: useful for a galaxy
              shot with a short lens.</li>
          <li><b>Brightness</b> — the stronger the stretch, the more the background
              and noise come up.</li>
          <li><b>Noise</b>, <b>more vivid colours</b> — adjust by eye.</li>
        </ul>

        <h3>🎨 The workshop: finishing with sliders</h3>
        <p>Once a series is processed, the <b>Workshop</b> button (on the target
        card or under the result) opens the image full size with sliders:
        brightness, sky black level, contrast, colours, framing. The image changes
        <b>right away</b>; “Hold: before / after” compares with the original
        settings; double-click a slider to reset it. <b>Save</b> has Siril redo
        the work on the full image: <b>16-bit PNG</b> (best quality, lossless),
        <b>JPG</b> (light, for sharing) or <b>16-bit TIFF</b> (for editing
        elsewhere) → <code>Target_atelier.png</code>.</p>

        <h3>Colours</h3>
        <p>The sensor is recognised from the camera (SV405CC → Sony IMX294) and the
        image centre from the target N.I.N.A. pointed at. Internet is needed
        (Gaia catalogue) the <b>first</b> time; the calibrated image is then kept
        aside for later finishing runs. Without Internet the image still comes out
        and the app tells you the colours are not calibrated.</p>

        <h3>What comes out</h3>
        <p><code>Target.fit</code> (linear, to process by hand) and
        <code>Target_processed.tif</code> (finished), in the night folder. Your
        original frames are never modified.</p>
        """


def main():
    app = QApplication(sys.argv)
    try:
        app.setStyle("Fusion")
    except Exception:
        pass
    win = OscStudioWindow()
    win.show()
    app.exec()


if __name__ == "__main__":
    main()
