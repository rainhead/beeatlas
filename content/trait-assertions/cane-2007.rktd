;; Cane, Griswold and Parker 2007, Table 1: the nesting substrates and nest
;; materials known for North American Osmia, compiled from the literature and
;; from unpublished records (beeatlas-f2wd.3; the grammar is Stelis's
;; taxon-assertions.rkt, the definitions are in glossary.rktd).
;;
;; DRAFT: transcribed from the PDF and not yet checked against it by a curator.
;; A draft is parsed and joined on every build, and its problems are reported,
;; but nothing in it is published until (status draft) becomes (status checked).
;;
;; Only the 40 atlas species in the table are here. How the table was read:
;;
;;   - One row is one assertion. Its sites are the row's "Nesting substrate"
;;     column; its materials are the "Nest plug, partition" column, which the
;;     table's key says covers "cell partitions and caps", so each material
;;     assertion names both parts.
;;   - "+" joins materials used together, so they share one assertion. A comma
;;     between materials means different investigators reported different
;;     materials, so it splits the row (only O. integra, below).
;;   - "?" marks one value as doubtful: (value uncertain).
;;   - `cited` holds the row's references, `verbatim` its codes, and `note` the
;;     "Details of nesting" column.
;;   - Where the printed epithet differs from the atlas's, `atlas-name` gives the
;;     atlas's spelling (cahuila, kincadii, penstemonis).
;;
;; Generated from a hand transcription; regenerate rather than editing many rows
;; by hand.

(trait-assertions
 (source cane-2007)
 (status draft)

 (species "Osmia integra"
   (nest (site (surface uncertain)) (material (mud uncertain)) (part partition plug)
         (cited "Hicks 1926, as O. novomexicana")
         (locator "Table 1")
         (verbatim "Surface?; M?")
         (note "Clustered mud cells under rock?"))
   (nest (site soil) (material leaf-pulp) (part partition plug)
         (cited "Sugden 1985; Gordon 2003")
         (locator "Table 1")
         (verbatim "Soil; L")
         (note "Linear in sand")))

 (species "Osmia lanei"
   (nest (site soil) (material leaf-pulp) (part partition plug)
         (cited "C. Otto and M. Mesler, unpublished data")
         (locator "Table 1")
         (verbatim "Soil; L")
         (note "Shallow subterranean, also reuses nest burrows")))

 (species "Osmia longula"
   (nest (site surface) (material mud) (part partition plug)
         (cited "Parker 1975")
         (locator "Table 1")
         (verbatim "Surface; M")
         (note "Single nest clump on side of stone")))

 (species "Osmia nifoata"
   (nest (site soil) (material leaf-pulp) (part partition plug)
         (cited "Fulton and Bergen 1935")
         (locator "Table 1")
         (verbatim "Soil; L")
         (note "Shallow subterranean")))

 (species "Osmia nigrifrons"
   (nest (site surface stem) (material mud) (part partition plug)
         (cited "Hicks 1926; Rust et al. 1974")
         (locator "Table 1")
         (verbatim "Surface, stem; M")
         (note "Clustered in culvert, or underground, or in stem nests")))

 (species "Osmia nigrobarbata"
   (nest (site soil) (material leaf-pulp) (part partition plug)
         (cited "Rozen and Favreau 1967")
         (locator "Table 1")
         (verbatim "Soil; L")
         (note "Shallow subterranean, ± linear")))

 (species "Osmia unca"
   (nest (site soil other-nests) (material mud leaf-pulp) (part partition plug)
         (cited "Stephen et al. 1969")
         (locator "Table 1")
         (verbatim "Soil, nests; M+L")
         (note "Shallow subterranean, also reuses nest burrows")))

 (species "Osmia californica"
   (nest (site wood stem) (material mud leaf-pulp) (part partition plug)
         (cited "Levin 1966; Rust 1974; Torchio 1989")
         (locator "Table 1")
         (verbatim "Wood, stem; M+L")
         (note "Ball of leaf pulp rolled in mud")))

 (species "Osmia grinnelli"
   (nest (site wood) (material leaf-pulp) (part partition plug)
         (cited "Parker 1985b")
         (locator "Table 1")
         (verbatim "Wood; L")))

 (species "Osmia marginipennis"
   (nest (site surface) (material mud leaf-pulp) (part partition plug)
         (cited "Parker 1980")
         (locator "Table 1")
         (verbatim "Surface; M+L")
         (note "Clusters in cracks of outcrops")))

 (species "Osmia montana"
   (nest (site wood stem) (material leaf-pulp) (part partition plug)
         (cited "Rust 1974; Torchio 1989")
         (locator "Table 1")
         (verbatim "Wood, stem; L")))

 (species "Osmia subaustralis"
   (nest (site wood) (material leaf-pulp) (part partition plug)
         (cited "Rust 1974; F. D. Parker, unpublished data")
         (locator "Table 1")
         (verbatim "Wood; L")
         (note "Beetle burrow, nest block")))

 (species "Osmia coloradensis"
   (nest (site wood stem) (material leaf-pulp) (part partition plug)
         (cited "Rust 1974; Hawkins 1975")
         (locator "Table 1")
         (verbatim "Wood, stem; L")
         (note "Also in burrows in Jeffrey pine cone")))

 (species "Osmia texana"
   (nest (site other-nests wood stem) (material leaf-pulp) (part partition plug)
         (cited "Hicks 1926; Mickel 1928; Rau 1937; Hobbs et al. 1961; Rust 1974; Hawkins 1975; Tepedino and Frohlich 1984")
         (locator "Table 1")
         (verbatim "Nests, wood, stem; L")
         (note "Primarily Anthophora bee nests in clay banks")))

 (species "Osmia aglaia"
   (nest (site wood) (material leaf-pulp) (part partition plug)
         (cited "Cane 2005b")
         (locator "Table 1")
         (verbatim "Wood; L")
         (note "In wooden nest blocks for Megachile rotundata (F.)")))

 (species "Osmia albolateralis"
   (nest (site stem) (material leaf-pulp) (part partition plug)
         (cited "F. D. Parker, unpublished data")
         (locator "Table 1")
         (verbatim "Stem; L")
         (note "Single nest")))

 (species "Osmia atriventris"
   (nest (site bark stem wood) (material leaf-pulp) (part partition plug)
         (cited "Graenicher 1906; Fye 1965; Horn and Hanula 2004")
         (locator "Table 1")
         (verbatim "Bark, stem, wood; L")))

 (species "Osmia atrocyanea"
   (nest (site wood) (material leaf-pulp) (part partition plug)
         (cited "F. D. Parker, unpublished data")
         (locator "Table 1")
         (verbatim "Wood; L")))

 (species "Osmia bruneri"
   (nest (site wood stem other-nests) (material leaf-pulp wood-chips) (part partition plug)
         (cited "Hicks 1926; Frohlich 1983; F. D. Parker, unpublished data")
         (locator "Table 1")
         (verbatim "Wood, stem, nests; L+W")
         (note "Sceliphron nests, soil banks and sand as O. bennettae")))

 (species "Osmia bucephala"
   (nest (site wood) (material leaf-pulp wood-chips) (part partition plug)
         (cited "Packard 1868; Krombein 1967")
         (locator "Table 1")
         (verbatim "Wood; L+W")
         (note "Wood chips from cavity interior added to leaf pulp")))

 (species "Osmia cahuila"
   (atlas-name "Osmia cahuilla")
   (nest (site bark)
         (cited "Cooper 1993; J. H. Cane, unpublished data")
         (locator "Table 1")
         (verbatim "Bark; B")
         (note "Single nest between bark and wood of stump")))

 (species "Osmia cobaltina"
   (nest (site stem) (material leaf-pulp) (part partition plug)
         (cited "F. D. Parker, unpublished data")
         (locator "Table 1")
         (verbatim "Stem; L")))

 (species "Osmia cyanella"
   (nest (site wood stem)
         (cited "Frohlich et al. 1988; F. D. Parker, unpublished data")
         (locator "Table 1")
         (verbatim "Wood, stem")))

 (species "Osmia densa"
   (nest (site wood) (material leaf-pulp (plant-fiber uncertain)) (part partition plug)
         (cited "Linsley and MacSwain 1951")
         (locator "Table 1")
         (verbatim "Wood; L(+F?)")
         (note "Beetle burrows")))

 (species "Osmia dolerosa"
   (nest (site wood)
         (cited "T. Griswold, unpublished data")
         (locator "Table 1")
         (verbatim "Wood")
         (note "Two bees from single nest block")))

 (species "Osmia inermis"
   (nest (site surface) (material leaf-pulp) (part partition plug)
         (cited "Zetterstedt 1840; Smith 1851, misidentified as O. parietina; Priesner 1981; Westrich 1989; Else and Edwards 1996")
         (locator "Table 1")
         (verbatim "Surface; L")
         (note "Clusters under rocks")))

 (species "Osmia iridis"
   (nest (site wood) (material leaf-pulp sand) (part partition plug)
         (cited "F. D. Parker, unpublished data")
         (locator "Table 1")
         (verbatim "Wood; L+S")
         (note "Sand grains imbedded in leaf pulp")))

 (species "Osmia kincadii"
   (atlas-name "Osmia kincaidii")
   (nest (site wood stem) (material leaf-pulp) (part partition plug)
         (cited "Parker and Bohart 1966; Rust 1987; Frohlich et al. 1988")
         (locator "Table 1")
         (verbatim "Wood, stem; L")))

 (species "Osmia laeta"
   (nest (site stem) (material leaf-pulp) (part partition plug)
         (cited "F. D. Parker, unpublished data")
         (locator "Table 1")
         (verbatim "Stem; L")))

 (species "Osmia nigriventris"
   (nest (site wood)
         (cited "Westrich 1989")
         (locator "Table 1")
         (verbatim "Wood")
         (note "Also pine bark, old stumps")))

 (species "Osmia penstemonis"
   (atlas-name "Osmia pentstemonis")
   (nest (site stem) (material leaf-pulp) (part partition plug)
         (cited "F. D. Parker, unpublished data")
         (locator "Table 1")
         (verbatim "Stem; L")))

 (species "Osmia pikei"
   (nest (site wood stem) (material mud) (part partition plug)
         (cited "Parker and Bohart 1966; Cripps and Rust 1985")
         (locator "Table 1")
         (verbatim "Wood, stem; M")))

 (species "Osmia proxima"
   (nest (site wood stem) (material leaf-pulp) (part partition plug)
         (cited "Fye 1965; Medler 1967")
         (locator "Table 1")
         (verbatim "Wood, stem; L")))

 (species "Osmia pusilla"
   (nest (site wood stem) (material leaf-pulp) (part partition plug)
         (cited "F. D. Parker, unpublished data")
         (locator "Table 1")
         (verbatim "Wood, stem; L")))

 (species "Osmia sculleni"
   (nest (site stem) (material leaf-pulp) (part partition plug)
         (cited "Parker and Tepedino 1982")
         (locator "Table 1")
         (verbatim "Stem; L")
         (note "Single nest in stem-trap")))

 (species "Osmia simillima"
   (nest (site gall wood) (material mud) (part partition plug)
         (cited "Packard 1868; Graenicher 1906; Scott 1993")
         (locator "Table 1")
         (verbatim "Gall, wood; M")
         (note "Clusters in oak-apple galls Amphibolips spp.")))

 (species "Osmia tanneri"
   (nest (site surface soil) (material mud) (part partition plug)
         (cited "Parker 1975; Tepedino and Boyce 1979; Torchio 1984")
         (locator "Table 1")
         (verbatim "Surface, soil; M")
         (note "Clusters beneath surface stones")))

 (species "Osmia tristella"
   (nest (site wood stem)
         (cited "F. D. Parker, unpublished data")
         (locator "Table 1")
         (verbatim "Wood, stem")))

 (species "Osmia nemoris"
   (nest (site other-nests stem) (material leaf-pulp (resin uncertain)) (part partition plug)
         (cited "Bohart 1955, as O. seclusa Sandhouse; Rust and Clement 1972")
         (locator "Table 1")
         (verbatim "Nests, stem; L(+R?)")
         (note "Soil burrows of Diadasia bees")))

 (species "Osmia lignaria"
   (nest (site wood other-nests) (material mud) (part partition plug)
         (cited "Rau 1926, 1937; Hicks 1934; Balduf 1962; Levin 1966; Krombein 1967; Medler 1967; Rust 1974; Torchio 1989")
         (locator "Table 1")
         (verbatim "Wood, nests; M")
         (note "Also crevices, mud or paper nests of wasps, and ground nests of bees, Xylocopa nests"))))
