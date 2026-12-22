#lang racket/base

;; The two marts recorded by species (beeatlas-edet): `--history
;; 'occurrences.parquet:<species>'` can answer only if dbt-build's history entry holds
;; each file's rows by canonical_name. Checked here: which artifacts have such a record,
;; that the column is one dbt promises, and, on real marts, that every row is counted.
;;
;; The last part is GATED: it needs built marts and duckdb, which the nightly has and CI
;; does not.

(require rackunit
         racket/file
         racket/list
         racket/string
         stelis/duckdb
         stelis/model
         stelis/project
         stelis/test-gate
         (except-in "beeatlas.rkt" project))

(define keys-of (project-resolve-store-keys beeatlas-project))
(define (artifact name) (hash-ref (graph-artifacts beeatlas-graph) name))

(for ([name (in-list species-keyed-marts)])
  (check-equal? (producer-of beeatlas-graph name) 'dbt-build
                (format "~a is recorded where dbt-build writes it" name))
  (check-equal? (artifact-provenance (artifact name)) 'derived
                (format "~a is derived, so its bytes still decide whether it changed" name)))

(check-equal? (for/list ([name (in-hash-keys (graph-artifacts beeatlas-graph))]
                         #:unless (memq name species-keyed-marts)
                         #:when (keys-of name))
                name)
              '() "no other artifact is recorded by key")

;; dbt enforces the marts' column list (the contract in schema.yml), so a column named
;; there is in the file, and one dropped there fails here rather than silently leaving
;; the history without its keys.
(let ([models (regexp-split #rx"\n  - name: " (file->string (build-path BEEATLAS "data" "dbt" "models" "marts" "schema.yml")))])
  (for ([name (in-list species-keyed-marts)])
    (define model (string-replace (symbol->string name) ".parquet" ""))
    (define block (findf (lambda (b) (string-prefix? b (string-append model "\n"))) models))
    (check-true (and block (string-contains? block "- name: canonical_name\n"))
                (format "the ~a mart's contract has canonical_name" model))))

(define marts (for/list ([name (in-list species-keyed-marts)]) (beeatlas-path name #f)))
(cond
  [(not (and (find-executable-path "duckdb") (andmap file-exists? marts)))
   (skip-or-fail "species-keys-test" "needs built marts and duckdb, and has not got both")]
  [else
   (for ([name (in-list species-keyed-marts)] [file (in-list marts)])
     (define keys (keys-of name))
     (define rows (duckdb-query #f (format "SELECT count(*) FROM read_parquet('~a')" file)))
     (check-true (pair? keys) (format "~a has keys" name))
     (check-equal? (for/sum ([k (in-list (or keys '()))])
                     (string->number (last (string-split (cdr k) ":"))))
                   (and rows (string->number (string-trim rows)))
                   (format "every row of ~a is counted under one key" name)))])
