#lang racket/base

;; Engine properties checked on beeatlas's real graph. Each of these lived as the
;; last section of a generic Stelis test (provenance-test, rebuild-policy-test,
;; edge-verify-test, rkt-imports-test) until the graph moved here (Stelis ADR 0020,
;; st-jh0); Stelis keeps the synthetic halves.

(require rackunit
         racket/list
         racket/path
         racket/runtime-path
         racket/set
         stelis/model
         stelis/cache
         stelis/explain
         stelis/provenance-datalog
         stelis/rebuild-policy
         stelis/edge-verify
         "beeatlas.rkt")

;; --- Provenance: the Datalog rules agree with the explanation walk ------------
;; Decisions computed by the real cache layer (stub resolve, throwaway cache dir,
;; nothing executes); the Datalog `stale' set must equal the walk's would-run
;; frontier, and each task's one-hop blames its recorded upstreams.
(define (frontier exps)
  (for/set ([e (in-list exps)]
            #:unless (and (eq? 'skip (decision-verdict (explanation-decision e)))
                          (null? (explanation-upstreams e))))
    (explanation-task e)))

(define-runtime-path here "graph-engine-test.rkt")
(let*-values ([(ordered pruned) (plan beeatlas-graph 'occurrences.db)])
  (define an-existing-file (path->string here))
  (define env
    (make-build-env (lambda (a _export-dir)
                      (case a [(occurrences.parquet taxa.csv.gz) an-existing-file] [else #f]))
                    #f
                    "/nonexistent-cache-dir"))
  (define exps (plan-explanations beeatlas-graph ordered env))
  (define thy (explanations->theory beeatlas-graph exps))
  (check-equal? (datalog-stale-tasks thy) (frontier exps)
                "occurrences.db plan: Datalog's stale set is the walk's frontier")
  (for ([e (in-list exps)])
    (check-equal? (datalog-direct-blames thy (explanation-task e))
                  (list->set (explanation-upstreams e))
                  (format "occurrences.db plan: one-hop blames (~a)" (explanation-task e)))))

;; --- Rebuild policy: the declared partial tasks are expressible ---------------
(check-not-exn (lambda () (check-partial-tasks beeatlas-graph beeatlas-partial-tasks))
               "the authored graph is a shape partial rebuilds can express")
(check-equal? (removal-policy beeatlas-graph 'notes-harvest 'notes-store.db)
              '(prune . "{}.json")
              "notes-harvest still prunes, with the template beeatlas.rkt declares")

;; --- Edge verification: which artifacts vary with the export dir --------------
(check-true (export-dir-artifact? beeatlas-path 'occurrences.parquet@export)
            "@export mart copy is an EXPORT_DIR artifact")
(check-true (export-dir-artifact? beeatlas-path 'places.json)
            "a terminal export target is an EXPORT_DIR artifact")
(check-false (export-dir-artifact? beeatlas-path 'occurrences.parquet)
             "the sandbox mart is a fixed-path (ambient) input")
(check-false (export-dir-artifact? beeatlas-path 'taxa.csv.gz)
             "a raw input is fixed-path")
(check-false (export-dir-artifact? beeatlas-path 'geographies_places)
             "a db-relation resolves to #f — not an EXPORT_DIR file")

;; --- Code tracking: the taxon node's address reaches into the engine ----------
;; taxon-derive.rkt requires the engine by collection path. An edit to the
;; inheritance rules or the DuckDB reader must still change the node's address,
;; or the node cache-skips after a reasoning change (Stelis st-egh, st-jh0).
(let ()
  (define code
    (for/list ([p (in-list (invoke-code
                            (task-invoke (hash-ref (graph-tasks beeatlas-graph)
                                                   'taxon-reasoning))))])
      (simplify-path (code-entry-path p))))
  (define (engine f) (simplify-path (collection-file-path f "stelis")))
  (check-not-false (memf (lambda (p) (equal? (file-name-from-path p) (string->path "taxon-derive.rkt")))
                         code)
                   "the seam itself is in the taxon node's code")
  (for ([f (in-list '("taxon-inherit.rkt" "taxon-edges.rkt" "taxon-risk.rkt"
                      "duckdb.rkt" "cache.rkt" "model.rkt"))])
    (check-not-false (member (engine f) code)
                     (format "the engine's ~a is in the taxon node's code" f)))
  (check-true (andmap file-exists? code)
              "every path in the taxon node's code exists, so the node can be cached"))
