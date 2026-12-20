;; Bartholomew et al. 2024: the species the Washington checklist marks as
;; introduced (beeatlas-tws9; the grammar is Stelis's taxon-assertions.rkt, the
;; definitions are in glossary.rktd).
;;
;; DRAFT: transcribed by a program from the paper's text and not yet checked
;; against it by a curator. A draft is parsed and joined on every build, and its
;; problems are reported, but nothing in it is published until (status draft)
;; becomes (status checked).
;;
;; How the paper was read:
;;
;;   - The paper puts an asterisk before the name of each species it counts as
;;     introduced, and defines it in the Methods: "any species with a likely
;;     native range that does not include Washington state (e.g. species from
;;     Europe or known only from the eastern United States)". So the assertion is
;;     about Washington (region washington), not about North America, and it is
;;     the authors' judgement. Bee-Gap's native status in the species_traits mart
;;     is a different question and disagrees for some of these (it calls Bombus
;;     impatiens and Xylocopa virginica native).
;;   - `locator` is the checklist entry's number. `verbatim` is the paper's
;;     legend for the mark.
;;   - Only the marked species are asserted. The paper does not mark the rest
;;     as native, so nothing is said of them. They are the species with an
;;     asterisk, the `introduced` column of data/checklists/wa_bee_checklist.tsv,
;;     which data/checklists/extract_checklist.py writes from the paper's text.
;;
;; Megachile concinna (entry 438) is the 17th marked species and is left out for
;; now. It is on the checklist only from this change, so it is not yet in the
;; species mart the nightly's gate reads before its build, and the gate
;; (stelis/taxon-derive-integration-test.rkt) fails on a draft that names a
;; species the mart lacks. Add it after the first nightly that lists it:
;;
;;  (species "Megachile concinna"
;;    (native-status introduced
;;      (region washington)
;;      (locator "Checklist entry 438")
;;      (verbatim "* Introduced")))

(trait-assertions
 (source bartholomew-2024)
 (status draft)

 (species "Andrena wilkella"
   (native-status introduced
     (region washington)
     (locator "Checklist entry 89")
     (verbatim "* Introduced")))

 (species "Anthidium manicatum"
   (native-status introduced
     (region washington)
     (locator "Checklist entry 396")
     (verbatim "* Introduced")))

 (species "Anthidium oblongatum"
   (native-status introduced
     (region washington)
     (locator "Checklist entry 400")
     (verbatim "* Introduced")))

 (species "Apis mellifera"
   (native-status introduced
     (region washington)
     (locator "Checklist entry 145")
     (verbatim "* Introduced")))

 (species "Bombus impatiens"
   (native-status introduced
     (region washington)
     (locator "Checklist entry 160")
     (verbatim "* Introduced")))

 (species "Hylaeus leptocephalus"
   (native-status introduced
     (region washington)
     (locator "Checklist entry 290")
     (verbatim "* Introduced")))

 (species "Hylaeus punctatus"
   (native-status introduced
     (region washington)
     (locator "Checklist entry 301")
     (verbatim "* Introduced")))

 (species "Lasioglossum buccale"
   (native-status introduced
     (region washington)
     (locator "Checklist entry 345")
     (verbatim "* Introduced")))

 (species "Lasioglossum leucozonium"
   (native-status introduced
     (region washington)
     (locator "Checklist entry 364")
     (verbatim "* Introduced")))

 (species "Lasioglossum villosulum"
   (native-status introduced
     (region washington)
     (locator "Checklist entry 351")
     (verbatim "* Introduced")))

 (species "Lasioglossum zonulus"
   (native-status introduced
     (region washington)
     (locator "Checklist entry 365")
     (verbatim "* Introduced")))

 (species "Megachile apicalis"
   (native-status introduced
     (region washington)
     (locator "Checklist entry 437")
     (verbatim "* Introduced")))

 (species "Megachile rotundata"
   (native-status introduced
     (region washington)
     (locator "Checklist entry 439")
     (verbatim "* Introduced")))

 (species "Osmia caerulescens"
   (native-status introduced
     (region washington)
     (locator "Checklist entry 500")
     (verbatim "* Introduced")))

 (species "Osmia cornifrons"
   (native-status introduced
     (region washington)
     (locator "Checklist entry 562")
     (verbatim "* Introduced")))

 (species "Xylocopa virginica"
   (native-status introduced
     (region washington)
     (locator "Checklist entry 271")
     (verbatim "* Introduced")))
)
