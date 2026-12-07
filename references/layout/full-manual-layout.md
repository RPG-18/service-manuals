# Full-manual presentation mappings

## Scope and provenance

`full-manual-layout.json` inventories all **757 physical pages**, choosing the 40-page `artifacts/bear650-errata-reviewed-20261115-01` overlay first and `artifacts/bear650-full-20261113-010323` otherwise. Every page records exact EN/RU paths and SHA-256. The source PDF identity is copied explicitly from the base manifest, not represented as a newly recomputed PDF digest.

This is a **presentation-only mapping**, not a new translation or extraction. The inventory and source-review observations below describe the original mapping work, not acceptance of a later PDF. That work did not change native EN/RU, PDF, historical RUN, helper, or image bytes, or run OCR/inference, installations, tests, or builds. Native images were decoded read-only for template comparison; review contact sheets/crops were displayed in memory only.

Native EN/RU reference sets, parents, children, page numbers and bounding boxes agree on all 757 selected pairs. Translated strings are not used to discover associations.

## Inventory and coverage

| Mapping | Count |
|---|---:|
| Split hand/wrench picture → tool text rows | 63 |
| Split special-tool picture + number/name boxes | 8 |
| Native table hand/wrench picture placements | 630 |
| Native two-column Part No/Part Name tables inventoried | 88 |
| Special-tool pictures placed in native table cells | 105 |
| Catalogue pictures placed in existing native columns | 65 |
| Catalogue pictures placed in presentation-only fourth column on page 54 | 9 |
| Blank-cell/existing-grid-hole picture placements | 704 |
| Nonblank-cell image-plus-text placements | 96 |
| Explicit picture-parent-of-table relationships | 131 |

There are **693 hand/wrench icons**, all assigned either to a split text row (63) or a native table (630). Known pilot pairs on physical 62, 63 and 251 and the special-tool block on 63 are retained exactly.

Icon recognition combines the three known pilot native images, small source bounding boxes, deterministic grayscale template comparison and exact source geometry. The broad supplementary small-image search found no additional matching icons outside the initial size band. Geometry is normalized to original PDF-point TOPLEFT coordinates; this is not OCR or semantic-nearness pairing.

All **63 split tool rows**, all **eight split special-tool boxes**, and all **seven exceptional icon/table associations** were directly checked against displayed crops of existing original `source.png`. Catalogue sources 45, 48, 52, 53, 54 and 55 were directly viewed. Dedicated contents sources 5, 8, 10, 24, 44, 58, 61, 692 and 739 were directly viewed. In total 63 distinct source pages had selected views/crops; this is **not whole-manual visual approval**. Per-page source-image hashes and per-mapping confidence distinguish visual checks from structural/template evidence.

## Integration contract

The JSON `pages` object uses decimal physical-page strings; all 757 keys are present.

1. `tool_rows`: `{picture_ref: text_ref | [text_refs]}`. Emit the hand icon in the left column and the complete ordered native tool label in the right column of one unbreakable two-column row. Explicit source-reviewed mappings take precedence over traversal adjacency. Consume only listed text refs, once; do not discard sibling procedure steps. When labels are native table cells or RichTableCell aliases, place the icon in that existing table instead of rendering its text aliases again.
2. `special_tool_blocks`: `{picture_ref: {rows: [[refs], [refs]], group?}}`. The picture spans two rows, with number at upper right and name below. Page 63's name uses **two** texts. Page 70's first box splits number/name across a group and the body; page 88 also crosses group/body boundaries. Consume only enumerated refs. An optional group is not permission to suppress other children. Traverse and account for every picture child, including native SPL labels; suppress a standalone decorative label only under the evidence contract below.
3. `native_table_layouts` is a **list** of `{table_ref, picture_ref, row, col, row_span, col_span, native_cell_index, kind, proof}` entries for blank cells or holes in the existing grid. `native_cell_index: null` means an existing logical grid hole, not a fabricated native cell. Preserve every actual native cell, including blank cells, in the ledger.
4. `native_table_nonblank_images` uses the same entry format but requires **image plus original cell text**. Never overwrite SPL, ST30937/A, 850, or any other cell value. The original cell callback must still execute with its original index.
5. **Multiple pictures may occupy one cell.** Concatenate entries in source-y order; do not overwrite a dictionary entry at `(row,col)`. SPL emblems and tool drawings can be separate native pictures. Some accepted native crops overlap a larger original picture; this mapping does not authorize dropping either asset.
6. `appended_image_columns` on physical 54 adds presentation-only column index 3. The original source visibly has nine illustration rows while the native table has only three columns. Exact picture IDs, row membership and source y-bounds are provided. Interior bounds are midpoints between native first-column labels, not claimed extracted border coordinates. Keep all native cells and `num_cols` unchanged in the source/ledger; add the column only to the rendered layout.
7. `table_parent_inversions` lists all explicit picture→table child edges. These often represent a small left-hand image as parent of a larger native table. Render the grouped table once, mark the parent image consumed only when its actual image is emitted, and process its other children exactly once. Never recurse back into that table while assembling an image cell.
8. `mapping_proofs` and placement `proof` record actual parent refs, zero-based parent-child indices, shared ancestor and source bounding boxes. A shared ancestor alone is not presented as a visual group proof.
9. Only pilot warning boundaries on pages 62/63 are retained. Do not extrapolate a warning's scope from nearby text or consume later groups indiscriminately.
10. Any unmapped picture/node must follow the renderer's ordinary complete native traversal. A missing presentation mapping is never an omission permission.

## Source Contents exclusion audit

The existing helper recognizes exactly **41 dedicated source contents pages**:

**5, 6, 7, 8, 10, 24, 44, 58, 60, 61, 93, 94, 140, 141, 171, 172, 206, 207, 247, 259, 267, 268, 355, 365, 383, 399, 415, 436, 455, 466, 496, 524, 544, 558, 571, 572, 640, 641, 691, 692, 739.**

This set equals **all 41 native `document_index` table pages**, with no difference. Excluding Contents alone leaves 716 physical source pages. This is a baseline, not the final inclusion count: separately evidenced intentionally blank pages must also be accounted for. Exact helper evidence and heading pointers are included; no additional Contents exclusions were needed in the inventoried native structure.

The scan covered every text and table-cell Contents/index literal, all remaining tables with predominantly numeric last columns, and text dot leaders. The eight non-contents numeric-table candidates are quantity/fastener tables on 29, 121, 233, 234, 287, 289, 291 and 299; keep them. Physical 21 is a hazards/handling page containing embedded labels “Contents”; keep it. Star Index procedures, index marks and related mechanical text are not source indexes and remain included. No unhandled text dot-leader sequence was found. The helper itself was not edited.

## Native-structure audit and renderer hazards

- Totals: **17,362 texts; 3,703 pictures; 1,102 tables; 1,787 groups**.
- No missing `$ref` targets anywhere in the selected native documents; no unreachable nodes from body/furniture; no parent-child mismatches; no duplicate child edges.
- Pictures own **8,789 texts, 131 tables and 15 groups**. A body-only or picture-label-only traversal is incomplete.
- All 64 rich table-cell `ref` targets are plain text nodes. Cell text equals referenced text in both selected EN and RU; there are no unsupported rich-cell target types. Record both source fields, but avoid accidental duplicate visible text. Exact rich-cell records are included.
- All 1,102 table orientations are `rot_0`. Native `data.grid` is a serialized derived projection: do not emit it a second time beside `table_cells`.
- Every native text has `orig` and `text`. `orig` is source-associated metadata, not an extra Russian paragraph.
- Ten picture-caption links and one table with two footnote links are listed under `auxiliary_caption_footnote_refs`. Those refs point to existing nodes and must not cause duplicate traversal. In particular physical 40's table footnotes reference texts 0 and 1.
- Full-box source images may contain English labels that also exist as native RU fields. Preserve the unchanged image and meaningful Russian captions, procedures, warnings and table text; do not pretend the English pixels were replaced. Decorative/callout OCR may be omitted from standalone rendering only with the evidence and ledger accounting below, never by discarding all picture children.

## Explicit layout limits

Nineteen special-tool table parent pictures span a full source box, not just its left-hand tool. They are individually listed under `residual_layout_limits.special_tool_full_box_pictures`. Most also have an accepted separate native tool crop, which is mapped into the left cell while the original composite remains separately accounted for.

Physical **201 `#/tables/0` / `#/pictures/5`** and **225 `#/tables/0` / `#/pictures/1`** have no independent native left-tool picture. Preserve the full source composite plus its native Russian table; do not fabricate a crop, treat the entire box as a tool-only image, or omit the picture. The complete composite special-tool examples on physical 16 and 85 are likewise not split using invented image assets.

## Parent verification to run

After integration, build with the existing LuaLaTeX toolchain and reconcile the renderer's field/image ledger against all selected source IDs, the 41 Contents exclusions and separately proven presentation omissions. Check the pilot rows, all eight split special boxes, multi-picture/nonblank special cells, page 54's appended illustration column, picture-parent inversion examples, the two composite-only exceptions and the presentation pilot below. The historical mapping review did not establish final rendered-PDF completeness or visual approval.

## Full-PDF assembly

`scripts/build_full_manual_pdf.py` selects the reviewed base/errata inputs, validates their hashes, applies these mappings, copies native image bytes unchanged, and writes a multifile LaTeX project plus `layout-manifest.json`. The ledger accounts for all 24,959 native fields, including excluded Contents, raster callouts and rich-cell aliases. It does not change or resolve source-block statuses.

The only compilation entrypoint remains `<output_stem>.tex` (`bear650-ru.tex` for the default configuration). It contains `\input` calls and the single document environment, not a second complete copy of the book. `tex/preamble.tex` and `tex/frontmatter/` hold the definitions, cover, publication explanation, Contents and any source material before the first chapter. `tex/chapters/<navigation-label>/chapter.tex` holds chapter text and ordered inputs for subsection files; third-level files are connected through their owning subsection. ASCII names use exact source page/ref navigation IDs, not Russian titles or inferred chapter numbers. A pilot keeps the same owner paths without emitting headings or text from unselected pages.

Leading subsections and third-level entries before the first genuine chapter remain preface material: `tex/frontmatter/<navigation-label>.tex` parts connect through `source-preface.tex`, with nested third-level parts attached to their subsection. They do not create chapters; their translator and editorial notes use the `source-preface` group.

The combined index stays at its original stream position in `tex/backmatter/index.tex`; translator notes use `tex/backmatter/translator-notes.tex`. Unresolved-register groups are chapter-bound `notes-<navigation-label>.tex` files (or `notes-source-preface.tex`). Editorial notes are separate `editorial-notes-<navigation-label>-src<run-first-page>.tex` parts; contiguous chapter runs retain paragraph order and stable pilot paths, including a `source-preface` fallback. Both categories record only their selected source pages. Several headings on one source page can start different files. Tables, warning arguments and compact picture blocks remain indivisible; all navigation marks retained in a shared block are listed on its actual file record. File boundaries add no page breaks or page furniture.

Compile from the publication directory with the unchanged command below. Move **the entire output directory**, including `tex/`, `images/`, `manual-style.sty` and the manifest; the root `.tex` alone is not standalone. Generated `\input` paths are relative to that directory. The versioned `tex_project` manifest inventory records each part's SHA-256, ordered inputs, source pages and exact navigation IDs separately from input hashes. The verifier rejects missing/changed parts, unsafe paths, cycles, repeated inputs and unreachable recorded files before reading the PDF. Historical manifests without this inventory retain their former PDF checks and explicitly report that multifile source integrity was not checked.

```sh
OUT="artifacts/bear650-ru-full-$(date +%Y%m%d-%H%M%S)"
.venv/bin/python scripts/build_full_manual_pdf.py --output "$OUT"
REPO="$PWD"
TOOLING="$REPO/artifacts/bear650-lualatex-pilot-20261114-173247/tooling"
export TEXMFHOME="$TOOLING/texuser/texmf"
export TEXMFVAR="$TOOLING/texuser/texmf-var"
export TEXMFCONFIG="$TOOLING/texuser/texmf-config"
(
  cd "$OUT" || exit
  for pass in 1 2 3; do
    "$TOOLING/texlive/bin/universal-darwin/lualatex" \
      -no-shell-escape -interaction=nonstopmode -halt-on-error \
      -file-line-error bear650-ru.tex > "lualatex-pass-$pass.log" 2>&1 || exit
  done
)
.venv/bin/python scripts/verify_full_manual_pdf.py "$OUT" --render
```

The verifier reconciles every native field and image, actual PDF text within each source-page range, image count, page bounds, bold inline references, and bookmark targets. `--render` creates a fresh `rendered-review/` directory for selected actual PDF pages; inspect those images before claiming visual approval. Rechecking without new renders omits `--render`. Text/geometry checks and selected visual review are not a new independent translation review or approval of unresolved source specifications.

### Source-bound navigation and warning scopes

The full builder also requires:

- [full-manual-navigation.json](full-manual-navigation.json): 94 explicit navigation targets. Numeric component lists and erroneous source headings cannot steal chapter entries. Three missing structural headings are inserted from existing Russian Contents titles without replacing native body text.
- [full-manual-warning-layout.json](full-manual-warning-layout.json): 388 closed warning/note scopes proven by original vector borders, plus 98 additional table-cell image placements. Header-only caution 329 and the artwork warning on 588 remain unframed; boundary punctuation on 468/577 remains outside the proven frame.

Native table line breaks are retained. Header repetition allows original blank grid holes but never crosses a row span or infers missing interval values. Table illustrations cannot be enlarged beyond their native physical height; meaningful child labels stay with their image cell. Large meaningful diagram label sets use three columns after the unchanged image; this is not a reason to print decorative OCR as standalone paragraphs.

The source-inspired style uses installed Arial Narrow for body text and Georgia Bold for dividers; the original Guardian families are not installed. Arial Unicode supplies circled digits and superscript zero, while Apple Symbols supplies the direct-current symbol. TeX dash/quote ligatures are disabled so literal incomplete references such as `См.-------` remain literal. PDF verification handles PDFium's discretionary-hyphen sentinel and canonical Unicode equivalence, and removes only generated running furniture when matching a paragraph across pages; it does not discard source minus signs or digits.

For a second immutable render set in an existing assembly directory, use `--render --render-directory rendered-review-final`. Earlier review images can remain alongside the final set. `checks.json` always describes the PDF hash checked by that invocation.

## Presentation acceptance contract

These are requirements for each new publication, not a claim that a particular output has passed. Use existing translated inputs without rerunning OCR. Keep the original PDF, raw, selected EN/RU, image bytes and earlier publication unchanged. Build into a new directory. Native translation coverage remains complete even when presentation omits a decorative label or an intentionally blank source page.

### Source-bound decisions and accounting

Classify using the selected EN structure/geometry and original source evidence, not translated strings, text length or traversal adjacency. Compare boxes on the same source page in normalized coordinates, preserving original bbox, `coord_origin`, page dimensions and source IDs in the evidence.

The publication manifest must account for every requested source page, text pointer and image, including relocated footers, reconstructed index entries, rich-cell aliases and omitted content. Each omission records its reason, source page/ref/pointer, exact source text where applicable, related picture ref, EN geometry, source render/crop evidence and hashes of the checked PDF, EN/RU and image inputs. Counting a field in the ledger is not proof that its omission is valid.

Ambiguous, absent or contradictory geometry cannot silently authorize suppression. Require an individually reviewed exception bound to the exact input hashes, source IDs, evidence and reviewer decision. Changed inputs invalidate the exception; unresolved cases remain visible. A blanket page-wide or parent-wide exception is not a substitute for field-level review.

### Five required presentation rules

1. **Section dividers:** only proven single-purpose section-title pages, with no procedure, warning, table or meaningful caption. Center the title horizontally and vertically within the body area; use bold type at exactly twice the body font size. Running furniture does not become body content. Short procedural pages and headings above useful content are not dividers.
2. **Footer:** relocate the native manual title to genuine bottom-page furniture, not a trailing body paragraph. Retain the selected native Russian title and its source provenance without duplicate body emission. Omit original printed counters from the lower footer, including separate numeric fields and counters joined to the title; keep them in the native-field ledger. Leave the physical-source marker above the body and the new PDF page number at bottom right. Check continuation pages after reflow.
3. **Russian alphabetical index:** rebuild groups and ordering from translated entry titles, with `Ё` treated as `Е` in the sort key only and unchanged Latin identifiers in a separate group. Preserve original spelling and every entry's provenance/targets. Use only evidenced source destinations and final PDF pagination; see [navigation rules](full-manual-navigation.md).
4. **Intentionally blank pages:** exclude only pure intentional-blank pages proven by the original notice/render and the absence of useful body content. A blank-page notice and running furniture are permissible; a lone step, warning, caption or diagram is not blank. Preserve the original source-page ID and evidence in the manifest, even though no output page is emitted.
5. **Image-internal OCR:** suppress standalone decorative text or redundant callout fragments only when the unchanged image represents them and no meaningful Russian text is lost. Preserve captions, legends, procedures, warning categories and text, table cells and technical explanations. A word inside a picture is not automatically decorative, and English pixels do not substitute for meaningful Russian text.

Never drop all children of a picture. The inventory above includes **131 picture→table edges**; picture parents can also contain warnings and procedures. Traverse and classify each child, render meaningful content exactly once, and retain the unchanged image. Bbox overlap, a parent edge, a small font or a short identifier alone is insufficient evidence of decorative OCR.

### Pilot and actual-PDF gate

Select source-backed pilot cases before full publication:

| Case | Required result |
|---|---|
| Single-purpose divider; short procedure as counterexample | Centered bold 2× title only on the divider; procedure retained |
| Manual footer; source page reflowing over several output pages | Native title in bottom furniture without the original printed counter; physical-source marker above body and new page number at bottom right |
| Intentional-blank page; one-step/warning/diagram page | Only proven blank page omitted, all source IDs accounted for |
| Russian index containing Е/Ё and Latin identifiers | New groups/order, spelling preserved, evidenced live destinations and final page labels |
| Decorative internal callout beside a meaningful caption | Only proven decorative standalone OCR suppressed; Russian caption retained |
| Picture-parent with a table/warning; ambiguous geometry | Useful children rendered once; ambiguity retained unless a hash-bound reviewed exception applies |

After final compilation, reconcile the full ledger, exclusion evidence, index entry coverage, final pagination, links and bookmarks. Run the existing verifier with rendering enabled and inspect the **actual final PDF renders**, including these pilot cases and every disputed exception. Check centering, font size/weight, footer placement, clipping, warning/table continuity and the absence of useless standalone OCR. Producing images without viewing them is not visual verification.

Record the checked PDF hash, actual commands/results, rendered and viewed page numbers, defects and limits. Source crops establish classification, not output quality. Compilation success, text counts and an earlier PDF's renders cannot pass this gate. Any later rebuild requires checks on the new PDF; selected visual review must not be described as whole-document visual approval.

### Implemented helpers and regression checks

`scripts/manual_presentation.py` separates blank pages, central dividers, bottom furniture and image-only callouts using EN provenance in normalized PDF coordinates. Unknown geometry stays visible. The callout rule is deliberately narrow: individual symbols, numeric scales, alphanumeric codes and explicit logo tokens. Ordinary words and fragments such as `BLINDNESS OR` remain translated text, even inside artwork. Caption/footnote links, table aliases, mapped tool labels, navigation and warning scopes are protected; source-blocked fields are not suppressed.

The full builder uses a 9.5 pt body and 19 pt bold centered dividers. `running_footer` fields are emitted through `fancyhdr`, not body traversal. `excluded_blank_page` and `image_internal_text` retain their original page/pointer/text and evidence in the ledger.

`scripts/manual_index.py` plans one combined sorted flow from explicitly selected index pages. Bear sources 752–753 share the resulting PDF range; their original physical IDs are not renumbered. All 119 entries, including original duplicates, remain. Twenty Latin heading fields and two explicitly reviewed U/V glyph crops are accounted separately. The original has no index destination numbers, so none are invented.

The examples above describe the historical Bear configuration. The full builder now accepts an explicit `--config` for another already reviewed native RUN; omission of that option retains the Bear defaults. Source-specific maps, index pages and acceptance evidence must be supplied and checked, not inherited from Bear. This publication path neither extracts nor translates a PDF.

```sh
.venv/bin/python -B -m unittest \
  tests.test_manual_latex tests.test_manual_presentation tests.test_manual_index \
  tests.test_full_manual_pdf tests.test_manual_latex_project
```

The PDF verifier independently checks the omission evidence, complete native ledger, retained image hashes, Russian index plan, shared index range, 19 pt bold centered title text, bottom-footer bands, native text and bookmark targets. Render inspection remains required; these checks are not a semantic review of every illustration.

Index group headings use a column-safe keep-with-next paragraph, not the page-oriented `Needspace` command: a page break inside a multi-column index can otherwise create an almost empty intermediate page. Verify the final index flow, not merely its sorted input.

Footer removal for PDF text matching is limited to the start/end of a page. Never globally substitute a native footer field such as `37`: it also occurs in `37.5`, `37,500 km` and figure IDs. Separate footer fields may occur in reverse extraction order on rotated pages, and source/output counters can share one line; regression cases cover both.

The current footer presentation omits source-proven counters, including the separate `13` on source page 13. `running_footer` ledger entries retain their complete native `text`, record the displayed title (or empty string) in `rendered_text`, and name the `omit_source_footer_counter` rule. Classification uses the English footer; edition dates and the `650` model identifier remain unchanged. The shared index uses the same rule. PDF text matching uses the displayed footer, not the retained source counter.

### Source-inspired typography

`scripts/manual-style.sty` owns the visual theme and is copied into each new publication with its SHA-256 in `layout-manifest.json`. The verifier checks both the source input and the copied stylesheet. This is a visual approximation, not the original Guardian font set or a facsimile. Font paths currently target the installed macOS fonts; a different host needs an explicitly selected, Cyrillic-capable font set and a new pilot, not a silent fallback.

The theme uses an edge-to-edge heavy/light header rule, narrow sans body text, serif bold dividers, a 12 mm column gap, red footer separators, numbered-heading rules, boxed figure references and thin-grid tables with white centered headers. The 9.5 pt body, 19 pt centered dividers, existing landscape-table policy, native field/image accounting and navigation remain unchanged. The cover must continue to identify the result as an unofficial translation.

Only existing source-verified warning scopes receive frames. Classify their heading from the selected English text: `WARNING` has a dark band and white heading, `CAUTION` a gray band, and `NOTE` a white band with italic body. An unknown category stops generation; color and shape must never reinterpret severity or invent a missing scope. Unresolved/unframed source warnings remain visible under their existing policy.

Before adopting this theme for another manual, inspect that original's cover, divider, normal procedure, each safety category, dense table and diagram. Keep those decisions separate from translation corrections. Compile a representative pilot and inspect actual renders, Cyrillic/symbol coverage, line wrapping, footer placement and table continuation before the full build. Confirm no missing glyphs or header-height warnings in the final log. Wide tables use unrotated landscape PDF sheets with horizontal furniture; the first following portrait page and landscape continuations require explicit inspection. This theme does not claim source-identical pagination.

### Cover attribution

The full builder reads the executor/model lines and social/support links from root `author.md`, copies that source into the publication and records its hash in the manifest. The supported credit format is plain text lines, blank separators and inline `[label](https://…)` links, not arbitrary Markdown. Text is escaped for TeX; link labels are underlined and become PDF URI annotations. The first credit line is emphasized. The unofficial-translation disclaimer stays separate and visible.

After changing credits, compile and view the actual cover, check the displayed text and all URI annotation destinations against `author.md`, and confirm that body pagination/navigation have not changed. Preserve earlier PDFs and do not edit translated native inputs to add editorial credits.

## Explicit Shotgun 650 publication

`shotgun650-publication.json` selects the immutable 712-page ROW V1 - DEC2023 RUN, no overlay, and separate Shotgun layout, presentation, warning and navigation maps. The source hash, selected EN/RU, accepted review ledger and source-exception acceptance are checked before output creation. The output directory must not exist. Accepted source blockers remain blockers; publication does not retrospectively approve or alter their translation.

The navigation map contains 91 source-backed chapter/subsection/diagram entries. Actual PDF named destinations (`src…`, `nav…`, `notes-src…`) bind source ranges, bookmarks, contents links and notes backlinks; TeX label names alone are not proof of PDF destinations. Configured publications use `page_number_offset: 0`: the cover counts as physical page 1 without a printed counter, and the next page prints 2. Historical/default Bear numbering retains an explicit offset of -1.

The combined index uses sources 707–708. Its 118 native entry fields yield 119 visible entries: one source-viewed field contains two distinct entries, «Датчик частоты вращения колеса в сборе» and «Колёса». Explicit `entry_parts` bind the complete EN/RU strings and disjoint source/text spans; they must cover every non-whitespace character, without automatically splitting ordinary wrapped entries. The full native field is retained once in coverage. Three reviewed S/U/V glyph crops are accounted separately. No term destinations are invented: the original index has neither target numbers nor PDF links.

The layout map places 74 original-viewed illustrations on sources 40–43 and 45–49 into their exact existing table rows. Native cells, including nonempty illustration cells, remain unchanged and visible. Recovered native images are accepted only through exact manifest file bindings or a hash-bound extraction handoff whose EN hash matches the selected input.

Native WebP assets remain byte-identical. TeX receives separate PNG rendering derivatives, recorded and verified against the native image's dimensions and exact RGBA. This conversion does not rewrite the RUN or its ImageRefs.

The correction config `artifacts/shotgun650-presentation-fix-20261121-112742/publication-v4.json` selects separate, reviewed replacement maps without modifying the original maps or RUN. Its `review_sources` are hash-checked inputs. Image-text decisions include body siblings rather than only picture children; retain substantive Russian labels, safety content, procedures and table data. A non-prose identifier, brand or tick omission requires original-viewed address-specific evidence. Boundary overreach needs a reviewer-bound geometry exception; omission of a decorative source-blocked token preserves its exact blocker and full translator-note entry. A token extracted into a native cell can be omitted only from the exact verified catalogue illustration cell containing its unchanged picture; never from a specification, header or rich cell. Cell pointers remain in the ledger.

`tool_image_parts` handles composite native pictures: an `icon` pixel rectangle plus explicitly reviewed `figureN` rectangles. Render upper regions before the tool row and lower regions after it; do not shrink a complete figure or warning into the icon cell. Full native bytes remain in the image inventory; `render_parts` records exact, non-resampled RGBA crops and their source-bound plans. `source_tool_rows` recovers an icon lacking a separate native picture from the proven source raster, with a publication-only `source-tool-<page>-<n>` ID; it never invents a native reference. Its separate asset ledger and crop must match the reviewed plan. The verifier checks complete part/asset coverage and the actual PDF image count, including these additional icons.

Where a single printed table row was extracted both as plain text and as a native table, `table_text_duplicates` keeps both native representations in the ledger but displays the row once. The proof identifies ordered target cells; their complete EN and RU must match the detached field with whitespace-only normalization. A blocked alias still links to the source note through its target cell. This is not a native `RichTableCell` reference. `picture_text_groups` place retained, source-reviewed labels, safety fragments and complete steps beside the correct illustration without changing native text or list markers. A catalogue label can follow its drawing within the verified illustration cell.

An explicitly approved revision overlay can add source questions through `accepted_revision_questions`. The separate decision binds the overlay manifest and both native language hashes for every new question. The builder validates the original acceptance first and keeps it unchanged; new unresolved pointers appear in the combined publication registry and linked translator notes. The verifier compares both acceptance records and the combined registry. A new question must not be treated as a resolved translation or silently covered by the base decision.

```sh
# Select --pages from the config's pilot_pages for the pilot; omit it for all 1..N.
OUT="artifacts/shotgun650-ru-full-$(date +%Y%m%d-%H%M%S)"
.venv/bin/python scripts/build_full_manual_pdf.py \
  --config artifacts/shotgun650-presentation-fix-20261121-112742/publication-v4.json --output "$OUT"
# Run the explicitly selected local LuaLaTeX three times inside OUT:
# lualatex -no-shell-escape -interaction=nonstopmode -halt-on-error \
#   -file-line-error shotgun650-ru.tex
.venv/bin/python scripts/verify_full_manual_pdf.py "$OUT" --render
```

The verifier checks the actual horizontal footer rule below the copied stylesheet's body boundary, not an arbitrary strip that may contain body text. Missing/ambiguous rules or rotated furniture fail verification; source counters are not allowed by a page-number whitelist. Rendered, directly viewed PDF pages and limitations must still be recorded in hash-bound visual reports. A passing pilot is not final-PDF visual acceptance.
