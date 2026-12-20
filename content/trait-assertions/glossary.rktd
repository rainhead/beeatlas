;; The glossary every trait assertion file in this directory shares (ADR 0049
;; decision 3; the grammar is Stelis's taxon-assertions.rkt).
;;
;; Each trait is declared with its kind, and each value is defined once for the
;; trait and property it belongs to, so the page says what a value means once,
;; not in every assertion:
;;
;;   (trait name scalar (value "definition") …)
;;   (trait name structured (property (value "definition") …) …)
;;   (trait name months)                    ; a flight season: month ranges
;;   (qualifier (name "definition") …)      ; e.g. the source's "?"
;;   (region (name relation "definition") …)
;;
;; A region's relation to Washington is within, overlapping, adjacent or
;; elsewhere. A source's term that fits no value here adds one in the same
;; change; it is not filed under the nearest value, and the source's own wording
;; stays in the assertion's `verbatim` field.
;;
;; An assertion whose value has no entry here fails the build, since a value with
;; no definition would publish a bare word.

(glossary

 (trait nesting scalar
   ;; Said once for every cuckoo lineage. HOW each lineage does it (invading a
   ;; stocked cell, or taking over a colony) differs, so it is in each
   ;; lineage's note in beeatlas.rktd, not here.
   (cleptoparasitic
     "A cleptoparasite — a \"cuckoo bee\" — builds no nest and gathers no pollen of its own: her young are raised on food that another bee gathered for its own offspring. Cuckoos are usually sparsely haired and wasp-like, having no need of a pollen-carrying brush."))

 ;; Where a bee nests, what she builds with, and which part of the nest the
 ;; material makes. An assertion names any of the three it knows. The first
 ;; values come from Cane, Griswold and Parker 2007's key to their Table 1.
 (trait nest structured
   (site
     (soil "A nest below the ground, whether she digs the burrow or reuses one.")
     (surface "Cells fixed to a hard surface, typically a stone.")
     (wood "A hole in wood: a beetle burrow or other cavity in dead wood, or a hole drilled in a wooden nest block.")
     (stem "The hollow or pithy stem of a plant, or a trap nest made of one.")
     (bark "Beneath or within the bark of a tree or stump.")
     (gall "An insect gall on a plant, such as an oak-apple gall.")
     (other-nests "An abandoned nest of another bee or wasp, in the ground or above it, such as the mud nests of Sceliphron wasps.")
     (paper-tube "A tube of paper or cardboard set out as a trap nest."))
   (material
     (leaf-pulp "Leaves she chews into a pulp or mastic.")
     (mud "Mud.")
     (sand "Sand grains, set into the material she builds with.")
     (plant-fiber "Plant fibres.")
     (resin "Plant resin.")
     (wood-chips "Chips or sawdust of wood or pith, sometimes chewed to a pulp, often from the walls of the cavity she nests in."))
   (part
     (partition "The wall between one brood cell and the next.")
     (plug "The plug that closes the nest after its last cell.")))

 ;; Whether a species belongs in the place. It is stated for a region, because a
 ;; species can be native to one and introduced to another.
 (trait native-status scalar
   (native "The species' native range includes the region.")
   (introduced "The species' native range does not include the region: it arrived there through people, whether by accident or on purpose."))

 (qualifier
   (uncertain "The source marks this as doubtful."))

 (region
   (washington within "The state of Washington.")))
