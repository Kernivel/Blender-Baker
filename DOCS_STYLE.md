# Docs style guide

How the Blender Baker docs are written. Read it before you write or edit them.
It is for Claude and is not published.

The rules come from Hugo's edits to the Retopo Tool docs. The "Before" and
"Cut" examples are from this `README.md`, in French like the docs. The other
examples are Claude's proposals, not Hugo's wording.

When Hugo edits the docs by hand, compare before and after, then update this
file. Replace a proposed example with the real edit.

## Firm rules

### Cut what does not help the reader bake

Remove internal mechanics, side benefits and text about the docs themselves.
Do not reword them.

- Cut: "Les deux invariants viennent de `plasticity-retop`, qui les a payés
  cher."
- Cut: "Sans conséquence — le chanfrein est piloté par `pbk_sharp`, pas par ces
  flags."

### Do not justify how the addon behaves

Say what happens. Leave out why it was built that way, and how it computes or
stores things. A reason that matters for the code goes in `CLAUDE.md`.

- Before: "Le matériau d'aperçu est volontairement peu spéculaire (`Specular
  IOR Level` à 0.2) : un miroir cache l'arête qu'on cherche justement à juger."
- After: "Le matériau d'aperçu est peu spéculaire."
- Cut: "C'est volontaire : le « Disable in viewport » (l'icône écran) est
  filtré hors de l'Outliner par défaut"

Keep a reason that changes what the user does. "Le nœud Bevel n'est évalué que
par Cycles" stays: it says which view shows the chamfers.

### Cut examples and reminders

If the sentence is clear without it, drop the example. Do not remind the reader
of something they already know how to do.

- Cut: "trois cents objets répartis en deux groupes ne font que deux
  matériaux"

### Put useful facts in their place

Say what the user must do, or what they will find in Blender or on disk. Put it
at the step where they need it.

- "Si tu modifies le high poly, relance le bake."
- "Les maps sont enregistrées dans le dossier de sortie ->
  `<Préfixe>_normal.png`"

### Condition first, then the action

- "Si des zones du high poly sont manquées, augmente **Extrusion**."
- "Si un high ne doit pas être baké, sors-le de la collection **High**."

### Give the benefit in one short sentence

- "Les objets restent séparés et gardent leurs modifiers."

### Use plain, literal words

No images, no storytelling.

- Before: "Faire tourner l'HDRI déplace les reflets sur les arêtes — un
  chanfrein invisible de face saute aux yeux quand la lumière le balaye."
- After: "Tourne l'HDRI pour voir les chanfreins sous un autre angle."

### Write short, complete sentences

- One fact per sentence, in the present tense.
- Do not join two ideas with a semicolon or a dash.
- Simple passive is fine: "Les maps sont enregistrées dans...".

## Tentative rules

- **Open a tool section with what the tool does.** The first sentence can start
  with the verb. "Crée un groupe par low et cherche ses high."
- **Do not describe in text what an image or a video already shows.** Keep the
  steps when the reader needs a key or a button to follow them.
- **No heading for a single note.**
- **Avoid negative headings**, except when the section solves a problem. Then
  name the problem the user sees. "Le bake est bloqué par un high sans low".
- **Replace the theory of a problem with its fix.** Give the likely cause, then
  what to do in Blender.
- **Do not describe feedback the user sees on screen**, such as icons and
  tooltip text. Keep the messages that block a bake.
- **One gesture, one sentence.** "Un second clic restaure les matériaux."
- **Put a short limit in a note.** "Un objet n'appartient qu'à un seul groupe
  de bake."
- **Name the exact button and where it is.** Use the English label shown in
  Blender: "**Show chamfers**, dans l'onglet **Bevel**", not "**Voir les
  chanfreins**".
- **Show a naming rule with its pattern.** Text first, then `<Nom>_low` and
  `<Nom>_high`.

## Baker words

Use one word for one thing.

- **high** and **low**: the meshes. A low can cover several high.
- **groupe de bake**: the high and the low that bake together.
- **groupe de bevel**: the objects that share a chamfer radius. Never write
  "groupe" alone when both kinds are possible.
- **map**: a baked image.

## Limits

- Untouched text is not proof of approval. Do not copy its style as a model.
- Fix typos in manually edited text, keep the wording, and say what you fixed.
- Apply these rules to the text you are asked to change. Do not rewrite other
  sections without being asked.
- Do not drop a step, a warning or a limit the user needs to make the docs
  shorter.
