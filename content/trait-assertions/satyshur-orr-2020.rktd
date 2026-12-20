;; Satyshur and Orr 2020: where Anthophora (Clisodon) terminalis nests. The
;; paper reports a nest in a wooden trap-nest block in Minnesota, and its Table 1
;; compiles every earlier record of the species' nests (beeatlas-f2wd.13; the
;; grammar is Stelis's taxon-assertions.rkt, the definitions are in
;; glossary.rktd).
;;
;; DRAFT: transcribed from the paper and not yet checked against it by a
;; curator. A draft is parsed and joined on every build, and its problems are
;; reported, but nothing in it is published until (status draft) becomes
;; (status checked).
;;
;; Bee-Gap gives this species "Ground", which is probably its genus's usual
;; habit: no record here is in the ground.
;;
;; How the paper was read:
;;
;;   - One row of Table 1 is one assertion, and the paper's own nest is one
;;     more. Its sites are the row's "Substrate" column.
;;   - A material is asserted only where the paper says what a nest was built
;;     with: Medler's nests (quoted in the Discussion) and the paper's own.
;;     The Introduction says the bee lines its cells with sawdust in all the
;;     early records, but it cites them together, so no single row carries it.
;;   - `cited` holds the work the row reports, `verbatim` the row's substrate,
;;     and `note` its place, date and details.
;;   - The last row of Table 1, Orr's unpublished note of bees "thoroughly
;;     investigating driftwood" near Eureka, California, records no nest, so it
;;     is left out.


(trait-assertions
 (source satyshur-orr-2020)
 (status draft)

 (species "Anthophora terminalis"
   (nest (site wood)
         (cited "Cockerell 1903")
         (locator "Table 1")
         (verbatim "Dead fallen pine")
         (note "Beulah, New Mexico, August 1902. The bee dug its own burrows; 3–4 cells a nest."))
   (nest (site wood)
         (cited "Sladen 1919")
         (locator "Table 1")
         (verbatim "Decayed but hard stump")
         (note "Hull (Gatineau), Quebec, 16 August 1913. The stump was \"riddled with the burrows\"."))
   (nest (site stem wood) (material wood-chips) (part partition plug)
         (cited "Medler 1964")
         (locator "Table 1; Discussion")
         (verbatim "sumac stem nest traps, \"poplar log\"")
         (note "Wisconsin, 1952–1962: 60 nests in trap nests of sumac stems, and one wild nest in a poplar log in Bayfield County. Cells of finely chewed sawdust; partitions and end plugs of coarser sawdust. Some bees dug into the undrilled, pithy ends of the stems."))
   (nest (site wood)
         (cited "Stephen, Bohart and Torchio 1969")
         (locator "Table 1")
         (verbatim "\"communal burrow excavated by a beetle in an aspen log\"")
         (note "Shared with Megachile inermis and an Osmia. The bees did not dig the burrow."))
   (nest (site wood)
         (cited "Brooks 1988")
         (locator "Table 1")
         (verbatim "\"driftwood among sand dunes\"")
         (note "Mad River Beach, Humboldt County, California."))
   (nest (site paper-tube)
         (cited "MacIvor and Packer 2015")
         (locator "Table 1")
         (verbatim "cardboard tubes in PVC trap nests")
         (note "Toronto, Ontario, 2013."))
   (nest (site wood) (material wood-chips) (part partition)
         (locator "Trap methods and nest description; Figs 1–2")
         (verbatim "pine/Douglas fir wooden nesting block")
         (note "Near Afton, Minnesota, 2016: a drilled 6.25 mm tunnel, slightly widened by the bee. Three cells lined with smooth, agglutinated wood pulp; partitions of wood fragments. A male and a female emerged."))))
