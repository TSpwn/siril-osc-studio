# Siril OSC Studio

**Version 0.6.0 🚧**

Traitement guidé pour **caméra couleur (OSC)** dans [Siril](https://siril.org) 1.4.x,
pensé pour s'enchaîner avec le plugin N.I.N.A. [Mode Débutant](https://github.com/TSpwn/ModeDebutant) :
on lui donne **le dossier de la nuit tel que N.I.N.A. l'a écrit**, il trouve les
cibles et va jusqu'au TIFF 16-bit fini.

*Guided processing for one-shot-color cameras in Siril 1.4.x. Point it at the
night folder written by N.I.N.A.; it finds the targets, adapts the calibration
to whatever frames exist, and goes all the way to a finished 16-bit TIFF.*

---

## 🇫🇷 Français

### Le principe

```
Astro/                         ← où N.I.N.A. enregistre (ex. C:\Astro)
├── 2026-09-23/                ← LA NUIT : c'est ce dossier qu'on choisit
│   ├── LIGHT/                 ← obligatoire
│   ├── DARK/  FLAT/  BIAS/    ← facultatifs
│   ├── M81.fit                ← sortie : empilement linéaire
│   ├── M81_processed.tif      ← sortie : image finie
│   └── _OSC_Studio/           ← travail intermédiaire (liens, jamais tes originaux)
└── _Bibliotheque_Darks/       ← masters darks, réutilisés d'une nuit à l'autre
```

1. **La nuit** — choisis le dossier daté (ou « 📅 Dernière nuit »). Les compteurs
   montrent ce qu'il contient.
2. **Les cibles** — N.I.N.A. range toutes les cibles d'une nuit dans le même
   `LIGHT/` ; l'app les sépare d'après l'en-tête FITS (cible, pose, gain). Une
   carte par série, avec ce qu'elle aura : darks, flats, calibration couleur.
3. **Le traitement** — type de cible, choix d'empilement et de finition,
   **Lancer**. Aperçu à la fin.

### Deux temps : empilement, puis finition

| | Ce que ça fait | Durée (119 photos de 30 s) |
|---|---|---|
| **Empilement** | calibre, trie, aligne, recadre, additionne → `M81.fit` (linéaire) | ~6 min, **une seule fois** |
| **Finition** | applique les filtres choisis à `M81.fit` → `M81_processed.tif` | ~1 min la première fois, **2 à 15 s ensuite** |

Tant que les photos et les choix d'empilement n'ont pas changé, **relancer ne
refait que la finition** : on change un filtre, on relance, on compare. L'image
« fond retiré + couleurs calibrées » est gardée de côté, donc les finitions
suivantes n'ont plus besoin d'Internet.

| Choix | Valeurs | Par défaut |
|---|---|---|
| Tri des photos *(empilement)* | toutes · écarter les 10 / 20 / 30 % les moins nettes | 10 % |
| Bords de l'image *(empilement)* | recadrer sur la zone commune · garder tout le cadre | zone commune |
| Fond de ciel | aucun · simple · ciel de ville · très fort | ciel de ville (couleur), simple (nébuleuse) |
| Couleurs | calibrées sur les étoiles (SPCC, secours PCC) · non | calibrées |
| Cadrage final | image entière · resserré · zoom ×2 · zoom ×3 | entière |
| Dominante verte | laisser · retirer | retirer |
| Luminosité (étirement) | aucun · doux · normal · fort | normal |
| Noir du ciel | laisser gris · sombre · bien noir | sombre |
| Bruit | aucun · léger · fort | léger |
| Couleurs plus vives | non · un peu · beaucoup | un peu |

Si un filtre échoue (pas d'Internet pour les couleurs…), l'image sort quand même
et l'app **dit lequel a été sauté**. Le script Siril exact du dernier traitement
est rangé dans `_OSC_Studio/<Cible>/dernier_traitement.ssf`.

### 🎨 L'atelier : la finition aux curseurs, en direct

Le script fait le gros œuvre (empilement, fond de ciel, couleurs) ; pour le reste,
le bouton **Atelier** (sur la carte de la cible, ou sous le résultat) ouvre
l'image en grand avec des curseurs : **luminosité, noir du ciel, contraste,
couleurs, cadrage, anti-bruit**, dominante verte. L'image change tout de suite.

- **Avant / après** en maintenant un bouton ; **double-clic** sur un curseur pour
  le remettre d'origine ; trois points de départ (naturel, contrasté, doux).
- L'aperçu est calculé sur une image réduite, avec les **mêmes formules** que les
  commandes Siril (`rmgreen`, `mtf`, `satu`) ; à l'enregistrement, Siril refait le
  travail sur l'image entière avec les mêmes nombres (3 à 5 s). L'anti-bruit
  n'est appliqué qu'à ce moment-là.
- **Enregistrer** → `M81_atelier.png` / `.jpg` / `.tif` dans le dossier de la nuit :

| Format | Pour quoi faire |
|---|---|
| **PNG 16 bits** *(conseillé)* | La meilleure qualité : aucune perte. Gros fichier. |
| **JPG qualité 100** | Léger, pour envoyer ou publier. Très légère perte, invisible à l'œil. |
| **TIFF 16 bits** | Sans perte aussi ; pour retoucher ensuite dans Photoshop, GIMP, Lightroom. |

Les curseurs sont gardés pour chaque cible (`_OSC_Studio/<Cible>/atelier.json`).

### Seules les photos sont obligatoires

| Il manque… | Ce que fait l'app |
|---|---|
| Darks | Prend un master de la **bibliothèque** aux mêmes réglages (pose, gain, offset, température). Sinon, sans darks. |
| Flats | Pas de correction du vignettage ; le retrait du gradient en rattrape une partie. |
| Bias (avec flats) | **Bias synthétique** calculé depuis l'OFFSET écrit par N.I.N.A. (caméras connues : SV405CC). |

Chaque master dark fabriqué rejoint la bibliothèque : **des darks faits une fois**
(bouchon + tissu noir, mêmes réglages, même température) servent ensuite à toutes
les nuits.

### Détails qui comptent

- **Photos pendant le refroidissement écartées** (option) : comparées à la
  consigne *finale* de la série — N.I.N.A. écrit la consigne intermédiaire de sa
  rampe dans `SET-TEMP`.
- **Résolution astrométrique** centrée sur `OBJCTRA/OBJCTDEC` (la cible centrée par
  N.I.N.A.), pas sur `RA/DEC` (la position que *croit* la monture, fausse de
  plusieurs degrés sans synchronisation).
- **SPCC** : capteur reconnu d'après `INSTRUME` (SV405CC → Sony IMX294…). Il faut
  Internet (Gaia DR3) ; si SPCC échoue, `pcc` est tenté ; si tout échoue, l'image
  sort quand même, avec un avertissement.
- **Fond de ciel** : `subsky -rbf -tolerance=5` en couleur. Avec la tolérance
  d'origine (1.0), le côté clair d'un voile de ville était *ignoré* au lieu d'être
  retiré ; sur M81 le fond est maintenant ~10 fois plus plat. Plan de degré 1 en
  bande étroite (préserve les grandes nébulosités).
- **Ordre des filtres** (fixe) : fond → couleurs → cadrage → vert → étirement →
  bruit → saturation. SPCC sur données **linéaires** ; le débruitage **après**
  l'étirement (avant, il sème des carrés noirs autour des étoiles).
- **Siril 1.4.4, `rmgreen`** : la commande laisse l'image dans un état où `crop`
  est refusé et où `denoise` travaille sur l'image d'avant l'étirement. L'app
  enregistre et recharge l'image juste après pour contourner.
- **Place sur le disque** : l'empilement écrit ~14 fois la taille des photos
  (35 Go pour 119 photos de 23 Mo), supprimés à la fin. L'app vérifie la place
  avant de commencer.

### Langue / Language

Français ou anglais : bouton **English / Français** en haut de la fenêtre (le choix
s'applique au lancement suivant). Sans choix enregistré, l'app prend la langue de
l'ordinateur.

*French or English: use the **English / Français** button at the top of the window
(applied at the next start). With no saved choice, the app follows the system language.
To add a language, see `ANGLAIS` and `tr()` at the top of `OSC_Studio.py`.*

### Installation

1. Copie `OSC_Studio.py` dans un dossier à toi (ex. `Documents/Siril-scripts`).
2. Siril : **☰ → Préférences → Scripts**, ajoute ce dossier, **Refresh**, **Apply**.
3. **Scripts → Scripts Python → OSC_Studio**. PyQt6 s'installe tout seul au
   premier lancement.

**Sans ouvrir Siril (Windows)** : double-clique `Lancer_OSC_Studio.cmd`, rangé à
côté de `OSC_Studio.py`. Il démarre Siril sans sa fenêtre et ouvre OSC Studio
directement ; la fenêtre noire est le journal de Siril. Un raccourci vers ce
fichier, posé sur le bureau, fait le même travail.

Les deux `.ssf` (`OSC_Full_Color`, `OSC_Nebula_HaOIII`) restent disponibles pour
l'ancienne organisation `lights/darks/flats/biases` complète.

### Testé

Siril 1.4.4, sur les vraies données d'une nuit N.I.N.A. (SV405CC + 135 mm, M81,
119 photos + 15 darks), sans interface (`siril-cli` + `pyscript`) : traitement
complet, finitions seules, zoom, chaîne nébuleuse (sur les mêmes photos, faute de
nuit en dual-band). L'atelier : aperçu comparé au vrai Siril (vert et `mtf` identiques, `satu` à 0,01 % près),
enregistrement PNG / JPG / TIFF dans Siril, fenêtre essayée à l'écran. Le moteur a ses tests, sans Siril ni Qt :

```
python tests/test_moteur.py
```

Pas encore vérifié : une vraie nuit avec filtre dual-band, des flats réels avec
la nouvelle mécanique, la fenêtre lancée depuis le menu de Siril (elle n'a tourné
qu'avec un faux Siril), macOS.

---

## 🇬🇧 English (short)

Pick the **night folder** written by N.I.N.A. (`LIGHT/`, optional `DARK/`, `FLAT/`,
`BIAS/`). Targets are split from FITS headers. Missing darks → matching master from
`_Bibliotheque_Darks` (filled automatically); missing bias with flats → synthetic
bias from `OFFSET` (known cameras). Plate solve is centred on `OBJCTRA/OBJCTDEC`,
SPCC sensor from `INSTRUME`. Outputs `<Target>.fit` and `<Target>_processed.tif`
in the night folder; your original frames are never modified.

Since 0.4.0 the work is split in two: **stacking** (slow, done once: frame
selection by wFWHM, two-pass registration, crop to the common area) and
**finishing** (fast, repeatable: background, colour calibration, final crop,
green removal, stretch, denoise, saturation). If the stack already matches the
frames and stacking choices, only the finishing is redone.

**Workshop (0.6.0)**: once a series is processed, the **Workshop** button opens the
image with live sliders (brightness, sky black level, contrast, colours, framing,
noise reduction). The preview uses the same formulas as Siril's `rmgreen`, `mtf`
and `satu`; **Save** has Siril redo it on the full image and writes
`<Target>_atelier.png` (16-bit, lossless, recommended), `.jpg` (quality 100) or
`.tif` (16-bit).

### License

MIT — see [LICENSE](LICENSE).
