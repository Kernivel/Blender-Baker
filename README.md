<img src="docs/assets/logo.svg" alt="Logo de Blender Baker" width="128">

# SP Bake Kit

Extension Blender qui bake les 7 mesh maps de Substance Painter d'un high poly
vers un low poly, **avec un chanfrein raytracé supplémentaire** — l'équivalent
de ce que fait Zen BBQ.

Onglet **SP Bake** dans la sidebar de la 3D View. Interface en anglais.
Testé sur Blender 5.1, compatible 4.2+.

## Installation

1. *Edit → Preferences → Add-ons → ▾ → Install from Disk…*
2. Choisir `sp_bake_kit-1.8.0.zip`.

L'extension s'active toute seule. Pour mettre à jour, réinstaller le zip par
dessus.

## Comment ça marche

Un modèle Plasticity a déjà de vrais congés, mais il reste des arêtes vives.
Plutôt que d'ajouter de la géométrie, on utilise le **nœud Bevel de Cycles** :
il arrondit la *normale d'ombrage* par raytracing au moment du rendu. Rien ne
change dans le maillage — seule la façon dont la lumière le frappe change.

Le pipeline en trois temps :

1. **Bevel** — on assigne au high poly un matériau qui contient ce nœud, et on
   règle le rayon. On peut le regarder dans le viewport avant tout bake.
2. **Bake** — Blender projette le high poly sur le low poly (*selected to
   active*). La normal map produite contient les congés réels **plus** le
   chanfrein du nœud Bevel. Les six autres maps sont bakées de la même façon
   avec des matériaux d'émission temporaires.
3. **Painter** — les PNG partent dans les slots *Mesh maps*.

À la fin du bake, la scène et les matériaux d'origine sont intégralement
restaurés, y compris si le bake échoue en cours de route.

> **Le nœud Bevel n'est évalué que par Cycles.** En EEVEE il renvoie la normale
> brute : le viewport afficherait des arêtes vives et donnerait l'impression
> que le réglage ne sert à rien. C'est pour ça que la visualisation bascule
> automatiquement la vue en Rendered/Cycles.

## Le panneau

Trois onglets suivent l'ordre du travail.

| Onglet | Contenu |
|---|---|
| **Input** | collections high et low, groupes de bake, matériaux |
| **Bevel** | rayon par défaut, rayons spéciaux, aperçu des chanfreins |
| **Maps** | maps à produire, résolution par matériau, dossier de sortie |

L'onglet **Input** contient aussi la conversion Plasticity. L'onglet **Maps**
contient aussi la projection, la qualité et l'aperçu des maps.

Le bandeau du haut montre ce qui sera baké. Le bouton **Bake mesh maps** reste
visible dans tous les onglets.

## Source Plasticity : convertir avant de baker

Le bridge Plasticity **tessèle chaque face CAD séparément**. Les deux faces qui
se rencontrent le long d'une arête B-rep portent chacune leur copie de chaque
sommet, à la même position sous des index différents : le maillage est un tas
de patchs désoudés, sans une seule arête partagée.

Pour le nœud Bevel c'est bloquant. Il raytrace la géométrie, et une arête vive
entre deux patchs désoudés n'est pas une arête du maillage — Blender n'y voit
que deux bords libres côte à côte.

**Input → Plasticity → Convert to high poly** règle ça une fois pour
toutes. L'opérateur duplique la collection **en conservant sa hiérarchie** —
les collections `Inbox` et `Outbox` de Plasticity sont aplaties puisqu'elles ne
portent aucun sens de modélisation, et les collections vides sont supprimées.
Sur chaque copie :

1. **Soude les bords de patch.** Les copies sont à distance exactement nulle,
   donc un epsilon minuscule suffit — et il est **plafonné à la moitié de la
   plus courte arête du maillage**. Une arête est le maillage qui affirme que
   ses deux extrémités sont des points distincts : souder par-dessus détruirait
   le triangle qui la porte. Les deux invariants viennent de `plasticity-retop`,
   qui les a payés cher. Seuls les sommets posés sur une arête non partagée
   sont candidats, jamais l'intérieur d'un patch.
2. **Classe les arêtes** par l'angle entre faces, ce qui n'a de sens qu'une fois
   soudé. Au-delà de l'**angle vif** (30° par défaut) l'arête est vive ; une
   jonction tangente congé → plan reste lisse. Aucune donnée du bridge ne dit
   ça directement.
3. **Écrit un masque `pbk_sharp`** (0/1 par sommet) que le nœud Bevel utilise
   comme multiplicateur de rayon.
4. Définit la nouvelle collection comme high poly du bake et masque la source
   **via l'icône œil** de l'Outliner. C'est volontaire : le « Disable in
   viewport » (l'icône écran) est filtré hors de l'Outliner par défaut, donc
   masquer avec lui laisserait la source sans moyen visible de revenir.

Les propriétés `groups` / `face_ids` du bridge survivent à la soudure — aucune
face n'est supprimée, donc l'ID map par faces CAD continue de marcher.

**Garder les normales Plasticity** (coché par défaut) réapplique les normales
analytiques du bridge après la soudure : ce sont elles qui finiront dans la
normal map, et elles valent mieux que tout ce que Blender recalculerait. Effet
de bord assumé : Blender peut alors marquer vives quelques arêtes de plus que
les géométriques, parce qu'il lui en faut pour représenter ces normales. Sans
conséquence — le chanfrein est piloté par `pbk_sharp`, pas par ces flags.

C'est une passe lourde : elle se lance **une fois**, pas à chaque bake.

## Bevel : arêtes vives, défaut et groupes

**Arêtes vives seulement** (coché par défaut) limite le chanfrein aux arêtes
classées vives par la conversion : le rayon devient `pbk_sharp × rayon`, donc
une jonction tangente ne reçoit rien. Un objet qui n'a pas l'attribut — jamais
converti — retombe automatiquement sur un rayon uniforme plutôt que de ne rien
produire ; le panneau signale combien d'objets sont dans ce cas.

Le **rayon par défaut** s'applique à tous les objets high poly, avec son
**unité** à côté du slider (µm / mm / cm / m). Un chanfrein sur une pièce de
quelques centimètres est une fraction de millimètre : exposé comme une longueur
Blender brute, le slider est impossible à viser. Choisir l'unité garde le
nombre dans une plage qu'une main peut régler. Par défaut : 1 mm.

Le rayon doit rester nettement plus petit que le plus petit congé réel du
modèle. `0` désactive le chanfrein.

Quand une pièce a besoin d'un rayon différent, on crée un **groupe** :

1. **+** dans la liste des groupes, régler son rayon.
2. Sélectionner les objets concernés dans la vue, **Assigner**.
3. **Retirer** les remet au rayon par défaut ; **Sélectionner le groupe**
   retrouve ses membres dans la vue.

L'appartenance est stockée sur l'objet, donc elle survit à la sauvegarde du
fichier. Supprimer un groupe libère ses objets sans les perdre. La liste
affiche le rayon et le nombre d'objets de chaque groupe.

Au bake comme à la visualisation, l'addon ne crée **qu'un matériau par valeur
de rayon** — trois cents objets répartis en deux groupes ne font que deux
matériaux.

## Groupes de bake

Onglet **Input**, section **Bake groups**. Un groupe contient un ou plusieurs high et un ou plusieurs
low. Un low reçoit seulement les high de son groupe.

**Fill groups** crée un groupe par low et cherche ses high dans cet ordre :

1. Le lien enregistré par Retopo Tool, si le low en a un.
2. Le nom : `<Nom>_low` prend `<Nom>_high`, `<Nom>_high_top` et `<Nom>`. Les
   suffixes `_lo`, `_lp`, `_hi`, `_hp` et `_Retop` marchent aussi.

Si tes meshes n'ont ni lien ni suffixe, renseigne les collections **High** et
**Low**. Si **High** est renseigné, seuls ses objets comptent comme high.

Un high sans low bloque le bake. Il apparaît dans la section **high without
low**, qui demande si un autre low le couvre :

- **Yes: <groupe>** : le low proposé le couvre. C'est le low le plus proche. Le
  pourcentage est la part du high qui est la plus proche de ce groupe.
- **Yes: other...** : un autre low le couvre, à choisir dans la liste.
- **No: not modelled** : son low a été oublié. Modélise-le, puis relance
  **Fill groups**.

Si un high ne doit pas être baké, sors-le de la collection **High**. Relancer
**Fill groups** ne change pas les groupes existants.

Pour faire un groupe à la main, sélectionne les meshes puis clique sur **+**.
Si aucun low n'est reconnu, l'objet actif devient le low. **Add as high** et
**Add as low** ajoutent la sélection au groupe actif. La loupe retrouve le
groupe de l'objet actif.

## Matériaux

Onglet **Input**, section **Materials**. Un matériau regroupe plusieurs low, donc
donne un seul texture set dans Painter. Les objets restent séparés et gardent leurs
modifiers.

**Fill from collections** crée un matériau par collection principale, à partir
des collections des high, sinon de celles des low. Les low déjà assignés ne
changent pas.

Pour assigner à la main, sélectionne les meshes puis clique sur **Assign** sous
le matériau voulu. Le clic droit dans la vue propose aussi **Assign to
Material**. Si
tu sélectionnes un high, ce sont les low de son groupe qui sont assignés.

- **N low** sélectionne les low visibles du matériau.
- **UVs** les ouvre ensemble en Edit Mode, toutes les faces sélectionnées. Lance
  ensuite ton dépliage habituel.
- **Remove selection** rend à la sélection son ancien matériau.

Si un matériau de ce nom existe déjà dans le fichier, il est réutilisé.

## Baker par matériau

Dans l'onglet **Maps**, section **Resolution**, coche les matériaux à baker et
choisis la résolution de chacun. Chaque matériau coché donne un jeu de maps.

Les fichiers s'appellent `<Matériau>_<map>.png`. Si tu remplis **Prefix**, ils
s'appellent `<Prefix>_<Matériau>_<map>.png`.

Le bake s'arrête si un low d'un matériau coché n'a pas de high ou pas d'UV map.
Un low sans matériau n'est pas baké.

Sans aucun matériau, l'addon bake un seul low : **Single low** dans l'onglet
**Input**, sinon l'objet actif.

## Visualiser les chanfreins

Onglet **Bevel → Preview → Show chamfers**. L'addon assigne un matériau gris
neutre au high poly et bascule la vue en Rendered/Cycles avec un HDRI studio.
Bouger le rayon d'un groupe met la vue à jour en direct.

Les réglages **HDRI, rotation et intensité sont dans cette même section** :
faire tourner la lumière est le geste qui révèle une arête, et devoir changer
d'onglet en plein réglage casserait le travail.

Le matériau d'aperçu est volontairement peu spéculaire (`Specular IOR Level`
à 0.2) : un miroir cache l'arête qu'on cherche justement à juger. Le slider
**Roughness** ne change que cet aperçu, jamais le bake.

Un second clic restaure les matériaux d'origine du high poly **et** l'affichage
précédent du viewport.

C'est le moyen le plus direct de régler un rayon : on voit le chanfrein sur le
modèle réel, pas sur une texture.

## Maps produites

| Map | Méthode | Fichier | Bits |
|---|---|---|---|
| Normal | bake `NORMAL` tangent + nœud Bevel | `_normal.png` | 16 |
| World space normal | émission, normale monde encodée (bevel inclus) | `_wsnormal.png` | 16 |
| ID | couleurs plates par groupe | `_id.png` | 8 |
| Ambient occlusion | nœud AO, `only_local` | `_ao.png` | 8 |
| Curvature | dérivée de la normal map (Sobel) | `_curvature.png` | 8 |
| Position | position monde, à la même échelle pour tous les matériaux | `_position.png` | 16 |
| Thickness | nœud AO en `inside` | `_thickness.png` | 8 |

Sources possibles pour l'**ID map** :

- **Groupes Plasticity** — lit `mesh["groups"]` / `mesh["face_ids"]` écrits par
  le bridge Plasticity : une couleur par face CAD, sans aucune préparation.
- **Vertex colors** — un attribut couleur existant, `Col` par défaut, celui
  qu'écrit `color_id_painter.py`.
- **Matériaux** / **Objets**.

## Workflow complet

1. Import Plasticity → high poly dans une collection dédiée.
2. Onglet **Input**, section **Plasticity** : **Convert to high poly**. Une fois.
3. Low poly retopo.
4. Section **Bake groups** : **Fill groups**, puis choisir pour les high restants.
5. Section **Materials** : créer les matériaux, puis **UVs** pour déplier chacun
   (îlots non superposés).
6. Onglet **Bevel** : régler le rayon par défaut,
   **Voir les chanfreins** pour le valider à l'œil, créer des groupes si
   certaines pièces demandent autre chose.
7. Onglet **Maps** : cocher les maps, choisir les résolutions et le dossier.
8. Section **Projection** : monter **Extrusion** si des zones du high sont
   manquées, la baisser si des surfaces éloignées se projettent par erreur.
9. **Bake mesh maps**.
10. Section **Preview** pour juger le résultat.
11. Dans Painter : *Texture Set Settings → Mesh maps*, charger chaque fichier.

## Aperçu des maps bakées

Onglet **Maps**, section **Preview** : choisir une map, cliquer **Show in
viewport**. Chaque matériau montre sa propre map.

- La **normal map** est branchée dans un Normal Map → Principled BSDF : on voit
  le chanfrein réagir à l'éclairage sur le low poly. Le format DirectX est
  ré-inversé automatiquement pour l'affichage.
- Les autres maps sont affichées **à plat** en émission, couleurs exactes.
  L'ID map est affichée en interpolation `Closest` pour garder des frontières
  nettes.
- **Masquer le high poly** (coché par défaut) cache le high pendant l'aperçu.
- **✕** restaure les matériaux d'origine du low poly.

Les maps sont aussi chargées comme datablocks image (`LOW_normal`…),
sélectionnables dans un Image Editor. Elles pointent sur les fichiers du
disque, donc l'aperçu fonctionne sur un bake d'une session précédente.

## Éclairage studio

Le bouton **Éclairage studio HDRI** bascule la vue courante entre son affichage
actuel et un éclairage HDRI ; un second clic la remet exactement comme avant.

Aucun setup n'est nécessaire dans ta scène : Blender embarque huit HDRI de
studio, et l'addon force `use_scene_world = False`, donc **aucun world ni
aucune lampe n'est ajouté au fichier**.

- **Material preview** : EEVEE, instantané — mais le nœud Bevel y est ignoré.
- **Rendered (Cycles)** : le seul mode où le chanfrein apparaît. Passe sur le
  device choisi (GPU par défaut) et active le **denoiser viewport** — sans lui,
  tourner autour du modèle est inutilisable.
- **Rotation** : le réglage le plus utile. Faire tourner l'HDRI déplace les
  reflets sur les arêtes — un chanfrein invisible de face saute aux yeux quand
  la lumière le balaye.
- **Afficher l'HDRI en fond** : décoché par défaut, fond neutre.

## Réglages qui comptent

- **Format normal** : OpenGL (défaut) ou DirectX. Doit correspondre au projet
  Painter.
- **Y-up (Painter)** : convertit World normal et Position du Z-up de Blender
  vers le Y-up de Painter. À laisser coché si le FBX est exporté avec la
  conversion d'axes par défaut.
- **AO samples** / **Samples scène** : seuls l'AO et le Thickness font du
  bruit. Les autres maps sont bakées à 1 sample, donc le temps de bake est
  dominé par ces deux-là.
- **Denoiser AO / Thickness** : activé sur ces deux passes uniquement. Les
  autres sont déterministes à 1 sample, un denoiser y lisserait des données
  exactes. Le panneau prévient si `device` est sur GPU sans GPU Cycles
  configuré — sinon Blender retombe silencieusement sur le CPU.
- **Intensité** (curvature) : la curvature est calculée depuis la normal map,
  donc elle hérite du chanfrein Bevel — exactement ce qu'on veut pour les
  générateurs d'usure de Painter.

## Limites connues

- Les collections dupliquées prennent un suffixe `.001` quand un nom existe
  déjà dans le fichier : c'est le comportement de Blender, pas un bug.
- La détection d'arêtes vives se fait **par angle entre faces**, pas depuis les
  données B-rep. Un congé très large peut passer sous le seuil et être vu comme
  une jonction tangente ; baisser l'angle vif dans ce cas.
- Les groupes de bevel sont **par objet**. Deux rayons différents sur deux
  faces du même objet ne sont pas possibles.
- L'AO et le Thickness utilisent `only_local` : seul l'objet lui-même s'occlut.
- Le fond hors UV reste noir ; seuls les îlots + la marge portent des données.
- L'ID map a quelques pixels de mélange sur les frontières entre groupes
  (~0,3 % de la surface), comme tout baker.
- L'aperçu viewport relit les PNG, donc en 8 bits pour AO / curvature / ID /
  thickness. L'Image Editor reste plus précis pour inspecter un dégradé.
- La sauvegarde de l'affichage est indexée par position de zone dans l'écran :
  réorganiser le layout pendant qu'un aperçu est actif fait perdre le fil au
  bouton de retour.
- Un objet n'appartient qu'à un seul groupe de bake.
- Un low n'a qu'un seul matériau de l'addon.
- L'objet **Cage** sert seulement pour le bake d'un seul low, sans matériau.
- Pas de support UDIM.

## Arborescence

```
blender_substance_bake/
├── sp_bake_kit/                 le paquet installable
│   ├── blender_manifest.toml    métadonnées de l'extension
│   ├── __init__.py              register / unregister uniquement
│   ├── constants.py             liste des maps, noms réservés, version
│   ├── shading.py               matériaux temporaires du high poly
│   ├── objects.py               groupes Plasticity, slots matériaux
│   ├── images.py                pixels, post-traitement, fichiers
│   ├── icons.py                 logo du panneau
│   ├── plasticity.py            soudure des patchs, detection des aretes vives
│   ├── groups.py                groupes de bake, correspondance high / low
│   ├── parts.py                 matériaux partagés, dépliage commun
│   ├── jobs.py                  liste de ce qui sera baké
│   ├── stage.py                 copies temporaires pour le bake
│   ├── bevel.py                 groupes de bevel, visualisation live
│   ├── bake.py                  l'opérateur de bake
│   ├── preview.py               aperçu des maps bakées
│   ├── viewport.py              éclairage studio HDRI
│   └── ui.py                    propriétés et panneau à onglets
├── .github/workflows/           création des releases
├── tests/                       tests headless
├── docs/assets/                 logo en SVG et PNG
├── build.py                     regénère le zip
└── sp_bake_kit-1.8.0.zip
```

Après modification des sources : `python build.py` reconstruit le zip en lisant
le numéro de version dans le manifeste.

## Déployer dans Blender

`python scripts/deploy.py` copie l'extension dans la version de Blender la plus
récente. Redémarre Blender pour charger le nouveau code.

Au premier déploiement, active **SP Bake Kit** dans *Edit → Preferences →
Add-ons*.

- `--list` affiche les dossiers trouvés.
- `--dest "<dossier>"` choisit un autre dossier d'extensions.

## Publier une release

1. Change la version dans `blender_manifest.toml` et `constants.py`.
2. Mets à jour le changelog et pousse sur `main`.
3. Pousse le tag : `git tag v1.6.0`, puis `git push origin v1.6.0`.

GitHub construit le zip et crée la release. Si le tag et les versions sont
différents, l'action échoue et rien n'est publié.

## Tests

`blender --background --factory-startup --python tests/test_bake_groups.py`

`blender --background --factory-startup --python tests/test_parts.py`

`blender --background --factory-startup --python tests/test_bake_parts.py`

## Changelog

- **1.8.0** — trois onglets : Input, Bevel, Maps ; un jeu de maps et une
  résolution par matériau ; croissant sur l'onglet Maps et le bouton Bake.
- **1.7.0** — parties : plusieurs low sous un matériau partagé, remplissage par
  collections, assignation au clic droit, dépliage de toute la partie.
- **1.6.0** — groupes de bake : remplissage par lien Retopo Tool ou par nom,
  bake bloqué tant qu'un high n'a pas de low, bake limité au groupe du low.
- **1.5.0** — interface en anglais ; rayon de bevel avec sélecteur d'unité
  (µm/mm/cm/m) ; hiérarchie des collections Plasticity conservée à la
  conversion (Inbox/Outbox aplaties) ; source masquée par l'icône œil ;
  matériau d'aperçu moins spéculaire ; contrôles HDRI dans la section Bevel ;
  correction de l'HDRI qui disparaissait au moindre déplacement de slider.
- **1.4.0** — conversion des meshes Plasticity (soudure des patchs, détection
  des arêtes vives), chanfrein limité aux arêtes vives, GPU et denoiser par
  défaut pour l'aperçu Rendered et pour l'AO / Thickness.
- **1.3.0** — groupes de bevel par objet, visualisation du chanfrein sur le
  high poly, panneau réorganisé en onglets façon `plasticity-retop`.
- **1.2.0** — éclairage studio HDRI basculable dans le viewport.
- **1.1.0** — aperçu des maps bakées ; packaging en extension.
- **1.0.0** — bake des 7 mesh maps avec bevel raytracé.
