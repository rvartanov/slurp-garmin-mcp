# Slurp brand

The approved artwork of Slurp. Use these files; never draw a new logo.

A glass with a straw, and a heartbeat as the drink: Slurp drinks your Garmin data. Chosen by
the maintainer on 22-12-2026 from three proposals. It follows the vector style of the MegaVibe
design system (`docs/artwork.md` there): a rounded tile, the MegaVibe gradient and lime.

| File | Use |
|---|---|
| `mark-dark.svg` | the mark on a dark tile; the default, and the source of every icon |
| `mark-light.svg` | the mark on a white tile, for light surroundings |
| `icons/` | favicons, apple-touch icon, 192 and 512 px icons, maskable icon, web manifest |

## Source and rights

Own work for this project, drawn as SVG with the help of an AI (Claude), without artwork or
fonts of others. It has nothing to do with Garmin's logo or trademarks. MIT, like the rest of
the repository.

## Making the icons again

Render `mark-dark.svg` to a 1024 px PNG with a transparent background, then, with the design
system beside this repository:

```bash
python3 ../design-system/tools/app_icons.py slurp-1024.png brand/icons --name Slurp \
  --background "#05070f" --svg brand/mark-dark.svg --url-prefix /assets/
```

Copy the files the web pages use to `src/garmin_mcp/access/web/icons/` and `icon-512.png` to
`dxt/icon.png`; a test checks that the copies are the same. `megavibe.svg` in that folder is the
MegaVibe mark, copied from the design system (`brand/megavibe/mark-dark.svg`).
