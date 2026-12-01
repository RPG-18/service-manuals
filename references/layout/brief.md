# Full-manual warning and residual cell-image geometry

## Inputs and scope

`full-manual-warning-layout.json` is an additive presentation map, not a native-document correction. All 757 page keys contain exact selected EN/RU paths and freshly computed hashes, using the existing base/40-page-overlay selection. Source PDF SHA-256 was recomputed as `299112315ec37163cb1bb9e4dd6589b49058b82ead16438554326c26dd02f914`; PDFium reported 757 pages. The prior layout file is separately hash-bound.

No source PDF, native JSON, image, builder, translation, or existing map was modified. No OCR, installs, builds, tests, linters, or PDF verification were run. Original-source crops and a native-image contact sheet were viewed in memory; no review rasters were written. This is source geometry work, not whole-manual visual or translation approval.

## Results

- **387/387** native `section_header` WARNING/CAUTION/NOTE headings have proven closed source scopes.
- **388 warning groups** on **251 pages**, including source132 `#/texts/7` NOTE, which is natively labeled `text` rather than `section_header`.
- All **five** existing pilot scopes on 62/63 agree exactly with their prior bindings.
- **98 additional image placements**, disjoint from the prior image mappings: 91 whole native pictures lie inside exactly one blank native cell; seven further torque icons have exact source-vector cell proofs where native blank-cell bboxes are missing or only text-height.
- No nonblank-cell placements, ambiguous multi-cell placements, or invented image crops were added.
- Residuals: one header-only caution (329), two boundary-crossing punctuation nodes (468/577), and one unframed artwork label (588).

### Required warning repairs

| Source | Heading | Body refs |
|---|---|---|
| 88 | `#/texts/8` | `#/texts/9`, `#/texts/10`; not text11 |
| 97 | `#/texts/4` | `#/texts/5` only |
| 97 | `#/texts/17` | `#/groups/5` = texts18–23, six separate items |
| 499 | `#/texts/3` | `#/texts/4`, `#/texts/5`, `#/texts/6` only |
| 515 | `#/texts/0` | `#/texts/1` only |
| 515 | `#/texts/5` | `#/groups/1` = text6, distinct NOTE |
| 515 | `#/texts/22` | `#/texts/23`, `#/texts/24`, distinct CAUTION |
| 37 | `#/texts/0` | text1, group0/text2, text3, group1/text4; keep heading with first body paragraph |

Body references preserve native traversal order. Groups are selected only when nonempty and every descendant is in scope; otherwise exact contained leaves/subtrees are selected. Empty groups are excluded. Source geometry, not adjacency, establishes warning membership.

### Required torque repairs

- 201 `#/pictures/3` → `#/tables/1`, row1/col0.
- 515 `#/pictures/5` → `#/tables/1`, row1/col0.
- Seven additional torque placements requiring original border geometry: 426/picture2, 427/pictures6+9, 428/picture3, 482/picture2, 487/pictures2+5. Each was visually checked with its complete source table row. The remaining additions include torque icons, hand/wrench icons and lubricant symbols, including existing native whole-cell crops. No full composite parent box was misclassified as a cell image.

## Geometry evidence

Each warning proof records source hash, native page height, heading bbox, header top/divider, closing rule, both pairs of side borders, exact PDFium path indices/bounds/segment counts, body boundary and expanded native ref coverage. Original bounds remain BOTTOMLEFT; normalized coordinates use the selected native page height. Path indices refer to zero-based recursive `page.get_objects(filter=[FPDF_PAGEOBJ_PATH])` order with default depth15. Native membership uses a 0.25-point containment tolerance; no next-step proximity rule is used.

Source262 has a divider shortened by approximately 1.029 points at each end relative to its top/bottom rules. Its explicit side-border pairs and original crop prove closure; this exception is recorded rather than globally weakening matching.

Each cell placement records exact picture/cell geometry, native cell index and spans, unchanged image identity/hash, and evidence method. The seven exceptional torque placements retain the deficient native bbox as evidence and separately record actual source-vector cell boundaries. Native geometry is not overwritten.

Selected original-source views: 37, 88, 97, 104, 132, 201, 262, 329, 426, 427, 428, 468, 482, 487, 499, 508, 515, 565, 577, 588. Per-proof flags distinguish the particular views checked; this list does not claim every item on those pages was visually checked. All 91 strictly contained native image candidates were viewed on a contact sheet. Pilot62/63 agreement is structural, not a new visual claim.

## Integration requirements and residuals

1. Merge `warning_groups` and append `native_table_layouts` to the prior layout. Compare each page's source hashes; do not silently apply this map to different native input bytes.
2. Defer only enumerated body refs until their heading is rendered. Emit heading plus body once as a closed block. Keep the heading with the first body item, explicitly including source37. Preserve unmapped mixed-group siblings and all source IDs.
3. Source132 NOTE/text7 is not a native section header: warning-map membership must control the rendering path, not the native label alone.
4. Concatenate multiple cell pictures in source-y order. Never overwrite original cell text or consume a composite parent implicitly. Existing image/field ledgers must still account for each native item once.
5. **329/text23:** source has only a CAUTION header at the page bottom, inside picture6; there is no same-page lower closure or body. This is explicitly unresolved. Do not infer the next-page scope or manufacture a closing boundary. Preserve the image/header; borderless text rendering is safer than a false closed warning.
6. **468/text20 and 577/text24:** stray `.` nodes have bboxes crossing the closing/left edge. Their source crops show dots at/below the box edge. They are not wholly contained; keep them outside the proven warning body through ordinary traversal. Do not suppress them. The actual caution sentence is fully mapped on each page.
7. **588/text7:** WARNING is tiny artwork text on the brake-reservoir cap inside picture0, not a section warning. It remains an image-associated label; do not promote it into a warning box.

Parent checks after integration: rebuild once, reconcile native field/image coverage, inspect the four required warning repairs plus source37, mixed-group deferral, source132's text-labeled NOTE, both required torque rows and the seven vector-cell exceptions. This worker did not run those checks.
