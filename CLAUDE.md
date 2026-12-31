# Blender Baker: working notes

Blender addon (package `sp_bake_kit`, shown as SP Bake Kit). It bakes a high
poly onto a low poly for Substance Painter.

It must work without Plasticity and without Retopo Tool. Their data is an
optional shortcut, never a requirement.

This file is for whoever changes the code. Reasons, measurements and rejected
alternatives go here, not in the docs.

## Commands

```bash
python build.py          # build sp_bake_kit-<version>.zip
python build.py --check  # check that the two version numbers agree
python scripts/deploy.py # copy the addon into Blender
blender --background --factory-startup --python tests/test_bake_groups.py
blender --background --factory-startup --python tests/test_parts.py
blender --background --factory-startup --python tests/test_bake_parts.py
```

The version is written in `blender_manifest.toml` and in `constants.py`. Change
both together.

## Writing the docs

**Read `DOCS_STYLE.md` before writing or editing the docs.** It holds Hugo's
writing style, with examples. It wins over the list below.

The docs are `README.md`, in French. The interface is in English.

- **Short paragraphs**, three or four lines, one idea each.
- **Lead with the point.** The first sentence says what is true.
- **Cut the clause after the dash.** If it matters, it is its own sentence.
- **Bullets are for parallel items**, not one sentence chopped up.
- **Not in this file's voice.** The docs say what the addon does, for a user.
  Measurements and rejected alternatives do not belong there.
- **Explain a thing once.** Link to the section that owns the subject.

## Writing code and interface text

- Comment blocks: 7 words at most.
- Function names: 4 words at most.
- Text shown to the user: 10 words at most.
- Use the active voice and the most common word.
