---
title: "Print File and Dieline Checklist for Custom Packaging Boxes"
seo_title: "Packaging Print File & Dieline Checklist (AI / PDF)"
slug: print-file-and-dieline-checklist
locale: en
target_keyword: packaging print file checklist
secondary_keywords: [dieline setup for boxes, bleed and safe zone packaging, print ready pdf packaging]
landing_page: /en/products/custom-color-printing
import: false
meta_description: "Step-by-step print file and dieline checklist for custom boxes: vector AI/PDF setup, bleed, safe zones, outlined fonts, CMYK/Pantone and finish layers."
---

# Print File and Dieline Checklist for Custom Packaging Boxes

Even well-designed packaging artwork can stall in prepress if bleed is missing, dieline strokes accidentally merge into the print layer or linked photos arrive in RGB. Preparing clean print-ready files before sending artwork to the factory saves revision cycles, protects colour intent and ensures every cut, fold and foil accent lands in the right position. Use this engineering checklist before submitting files for folding cartons, corrugated mailers or rigid box wraps.

## 1. File formats and vector structure

Supply final packaging artwork in editable vector format so prepress technicians can verify trapping, colour separation and die registration without degrading sharpness.

- **Preferred formats:** Adobe Illustrator (`.ai`) or press-ready vector PDF (`PDF/X-4` or high-resolution press PDF with editable vector paths preserved).
- **Avoid flattened raster files** such as JPEG or PNG for box layouts; logos, barcodes, regulatory text and dielines must remain crisp vectors.
- **Embed or package raster photos:** Any placed photographic images must be embedded at 100% print scale or supplied inside a packaged `Links` folder so nothing drops out on opening.

## 2. Dieline layer separation and glue flaps

Always build artwork directly on the structural dieline provided or verified by the box manufacturer. Because board thickness shifts panel widths and tuck allowances, generic templates rarely fold cleanly.

- Place the dieline on a **dedicated top layer** named `DIELINE — DO NOT PRINT`.
- Assign distinct spot colours for **cut lines** (solid stroke), **crease / fold lines** (dashed stroke) and **perforations** (dotted stroke).
- Set all dieline strokes to **overprint stroke** so they do not knock out white gaps into background ink beneath them.
- Keep **glue flaps free of ink, varnish and lamination** unless instructed otherwise; coatings interfere with adhesive bonding and can cause cartons to pop open in storage.

## 3. Bleed and safe zone guidelines

Mechanical die-cutting and folding operate within slight physical tolerances. Bleed and safe zones keep minor shifts invisible on the finished box.

| Structural zone | Standard rule | Purpose |
|---|---|---|
| Outer bleed | Extend background artwork at least 3 mm beyond all cut lines | Prevents thin white paper strips along trimmed edges |
| Safe zone (margin) | Keep text, logos and barcodes at least 3–5 mm inside cut and fold lines | Prevents text from clipping or cracking across creases |
| Window cut-out clearance | Keep critical graphics clear of window edges and glue zones | Preserves board strength and clean film bonding |
| Inner wrap turn-in (rigid boxes) | Extend wrap background across full turn-in allowance | Ensures smooth colour wrap around board edges |

If a design places a tight coloured frame parallel to a box edge, widening the margin makes the finished edge look noticeably more balanced after die-cutting.

## 4. Typography, thin lines and barcodes

- **Convert all live fonts to outlines (curves)** before sending final files, while keeping an editable copy archived on your side for future text edits.
- **Watch small reverse (white) text** placed over dark multi-colour CMYK backgrounds: slight plate registration shifts can blur tiny letters. Set small body copy in a single colour channel (such as 100% black) or increase font weight when knocking out of rich dark fills.
- **Verify minimum stroke widths** for positive and reversed rules so thin graphic borders stay unbroken on press.
- **Build barcodes in pure vector black (`0/0/0/100`)** on a light, high-contrast background with quiet zones preserved on both sides so retail scanners read reliably.

## 5. Colour setup and image resolution

- Set the document colour mode to **CMYK** rather than RGB; screen RGB colours shift unpredictably during automatic conversion.
- Name every spot colour using exact **Pantone swatch codes** (including `C` for coated stocks or `U` for uncoated stocks). Unsure whether your design needs spot inks? Review [CMYK vs Pantone for packaging](/en/articles/cmyk-vs-pantone-packaging).
- Ensure all raster images are **at least 300 DPI at actual print size**; upscaling low-resolution web graphics causes visible pixelation.
- For large dark black areas, ask prepress for a **rich black formula** rather than dumping maximum ink across all four channels, which slows drying and increases scuffing.

## 6. Separating special finishing layers

Effects such as hot foil stamping, spot UV varnish, embossing and debossing require separate dies or screens. Never merge them into the CMYK artwork layer.

- Create one **separate top vector layer per finish** (for example `FOIL_GOLD`, `SPOT_UV`, `EMBOSS`).
- Fill finish shapes with a single custom spot colour set to **overprint fill** and align them precisely to the underlying artwork.
- Avoid placing fine foil lines or spot UV directly over score lines where folding can crack the coating.

## 7. Quick submission checklist before sending files

1. Built on the confirmed factory dieline for your exact box style (see [folding carton styles](/en/articles/folding-carton-styles) if choosing structures).
2. Dieline isolated on a non-printing overprint layer; glue areas left clear.
3. Minimum 3 mm bleed extended past all exterior cut lines; logos and text inside safe zones.
4. All fonts converted to outlines; barcodes in 100% vector K.
5. Document in CMYK with exact Pantone spot names and 300 DPI embedded images.
6. Foil, UV and emboss artwork placed on dedicated vector layers.
7. Include a low-resolution preview PDF showing both artwork + dieline and artwork alone for quick visual cross-checking.

## Next steps

Explore box structures in our [3D product showcase](/en/products#color-printing), verify box exterior dimensions and carton volume in our [box volume calculator](/tools/box-calculator?product=color-boxes), review [custom color printing](/en/products/custom-color-printing), [custom printed boxes](/en/products/custom-printed-boxes) and [offset printing services](/en/products/offset-printing-services), or [send your artwork for a quote](/contact?product=color-printing).
