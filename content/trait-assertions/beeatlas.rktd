;; The atlas's own trait assertions (ADR 0049; the grammar is Stelis's
;; taxon-assertions.rkt, the definitions are in glossary.rktd).
;;
;; Each clause asserts that a trait holds for a taxon AND EVERYTHING BELOW IT.
;; One line here characterizes a whole subtree: "Nomadinae" reaches 52 species on
;; the beeatlas checklist across 4 tribes and 5 genera. That leverage is the point
;; — ADR 0008 accepted taxon reasoning as the value prop precisely because sparse
;; high-rank knowledge fills per-species gaps that no per-species source has.
;;
;;   (rank "Name" (trait value (hosts "…") (note "…")))
;;
;; `hosts` is the substance for a parasite: what it attacks is exactly what
;; differs between Nomadinae and Psithyrus and Stelis. `note` says what is
;; particular to the lineage, such as how it parasitizes; what the value MEANS is
;; in the glossary, said once.
;;
;; rank — one of: family subfamily tribe genus subgenus species
;;
;; This file differs from a literature source's in three ways. Its assertions are
;; the only ones the conflict check and the cuckoo-bee host edges read. It may
;; name a taxon with no local species, which is reported rather than failing. And
;; it alone holds corrections to literature assertions:
;;
;;   (correct (source cane-2007) (species "Osmia integra") (trait nest)
;;            (cited "Hicks 1926")              ; fields that pick out one assertion
;;            (overruled (site surface) (material mud))
;;            (replace (site soil) (material mud))   ; or (retract)
;;            (reason "…"))
;;
;; Each assertion sits at the HIGHEST rank verified wholly cleptoparasitic against
;; the data, not assumed: Melectini and Dioxyini are parasitic as entire tribes,
;; while Sphecodes and Coelioxys stop at genus because their tribes also hold
;; ordinary pollen-collecting bees (Lasioglossum beside Sphecodes, Megachile
;; beside Coelioxys).
;;
;; Vocabulary is the atlas's own (lowercase, unabbreviated), deliberately NOT the
;; Bee-Gap spelling in species_traits.nesting ("Host Nest"). The two stay separate
;; published fields; the derivation reports how well they agree, and the site
;; decides how to merge them.
;;
;; Editing this directory re-runs the reasoning node: it is an input ARTIFACT of
;; the graph, content-addressed like any other data. Its forward-only store is git
;; — settled by Stelis ADR 0011, not a placeholder for a database: a claim that
;; outranks a cited source wants the review a commit already carries.

(trait-assertions
 (source beeatlas)
 (status checked)

 (subfamily "Nomadinae"
   (nesting cleptoparasitic
     (hosts "ground-nesting bees, chiefly Andrena, with Agapostemon, Lasioglossum, Melitta and Colletes among the recorded hosts")
     (note "The female lays in a cell the host has stocked; her larva kills the host's egg or young larva and eats the store.")))

 (subgenus "Psithyrus"
   (nesting cleptoparasitic
     (hosts "other bumble bees")
     ;; Genuinely particular: this is social parasitism, not simply cell
     ;; robbery — the only lineage here that subverts a colony rather than a cell.
     (note "Alone among these lineages the cuckoo bumble bees parasitize a whole colony rather than a single cell: the female has no worker caste of her own, so she kills or subdues the host queen and leaves the host's workers to raise her offspring.")))

 ;; The genus this build system is named for — and, like the others, a cuckoo.
 (genus "Stelis"
   (nesting cleptoparasitic
     (hosts "mason and leafcutter bees, especially Osmia, Anthidium, Heriades and Megachile")))

 (tribe "Melectini"
   (nesting cleptoparasitic
     (hosts "digger bees — Anthophora and Habropoda")
     (note "The newly hatched larva is equipped with long sickle-shaped jaws it uses to kill the host's egg, and which it later moults away.")))

 (tribe "Dioxyini"
   (nesting cleptoparasitic
     (hosts "mason, leafcutter and carder bees — Osmia, Megachile and Anthidium")))

 (genus "Sphecodes"
   (nesting cleptoparasitic
     (hosts "sweat bees, chiefly Lasioglossum and Halictus, and some Andrena")
     (note "Known as blood bees for the red abdomen most species carry. Unusually, the female often destroys the host's egg herself rather than leaving the work to her larva.")))

 (genus "Coelioxys"
   (nesting cleptoparasitic
     (hosts "leafcutter bees, chiefly Megachile")
     (note "The female's sharply pointed abdomen — the source of the name sharp-tailed bee — lets her pierce the wall of a host's closed leafy cell to lay inside it."))))
