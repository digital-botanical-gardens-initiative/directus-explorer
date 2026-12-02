# Directus PostgreSQL schema audit, 2026-12-02

**144 of 150 foreign keys lack a supporting index on the referencing table.** Every SQLippy object in this set matched a read-only query of the production PostgreSQL catalog by table and constraint name. This affects 103 relationships on domain tables and 41 on `directus_*` tables. The constraint still enforces the relationship. The missing index matters when PostgreSQL searches for child rows, for example when filtering injections by batch or when deleting a referenced parent.

## What to investigate first

| Production column | Why it matters | Evidence |
|---|---|---|
| `MS_Data.batch` | Retrieve the injections belonging to a batch | `EXPLAIN (COSTS OFF) SELECT id FROM public."MS_Data" WHERE batch = 191` planned a sequential scan |
| `Dried_Samples_Data.field_data` | Retrieve the dried samples for a field observation | `EXPLAIN (COSTS OFF) SELECT id FROM public."Dried_Samples_Data" WHERE field_data = 77754` planned a sequential scan |
| `Field_Data.taxon_ref` and `Taxa.parent_ref` | Find observations assigned to a taxon or taxa below a parent | Both foreign keys lack a leading index. Traversal from a child to its parent can already use the parent's primary key |

The two plans are estimates. No workload timings or rows read were measured. Sufficiently small tables and filters that match most rows can legitimately use a sequential scan. Compare a representative export on a populated staging database with and without the candidate index. Measure read benefit and write overhead before proposing production changes. The `resolution` entries in the raw report are illustrative. Mixed-case production identifiers need double quotes in SQL.

## Classifying the 563 warnings

| Warnings | SQLippy finding | Interpretation |
|---:|---|---|
| 144 | `unindexed_foreign_key` | Verified against the production catalog. Prioritize frequently used reverse lookups |
| 35 | `json_type` | Includes `Field_Data.taxon_parent_col_ids`. Evaluate `jsonb` only where queries inspect or index the contents and exact input representation need not be preserved |
| 42 | `unbounded_text_column` | Includes `Batches.comments`. A length cap needs a domain or operational reason |
| 342 | Style rules | Includes naming, foreign-key suffixes and `serial` keys. Renaming Directus fields affects API consumers. These warnings alone do not justify migrations |

All 563 results had level `warn`, across 13 rules. A warning is one rule applied to one object. Several rules can flag the same object. No application query log, security configuration, workload measurements or row-level data were part of the SQLippy audit. Missing taxonomy values and sample links require separate data checks.

## Scope and verification

Source `directus-prod-database-1`, database `directus`, schema `public`, PostgreSQL `13.8`. No production writes. The [backend](https://github.com/connetto-rs/pg_diesel/tree/d28735197b84d834b010fbe830c7199c5443b7f5) supports PostgreSQL 14–18. The schema-only dump was restored to an isolated PostgreSQL `17.5` container. Before moving the 62 non-extension tables into a separate audit namespace, a sorted catalog comparison between the source and the restore matched on table names, 836 column names/types/nullability, 240 constraint names/definitions and 90 index definitions. SHA-256 of both catalog lists was `2021dede47feb8aa2b8d79f414b70d8324822e425028d9e3556806f3aa4dbdbb`. Of the 62 tables, 27 have the `directus_` prefix. The comparison excludes extension-owned tables. No repository branch or development database was audited.

The retained run used [SQLippy](https://github.com/connetto-rs/SQLippy/tree/d489cfbea6fbcc48c74041b1436ab5fbb37d9032) with `DefaultConstrainer<PgDieselDatabase>` at default levels, excluding per-function checks. The schema dump has no application functions. An unrestricted run reached PostgreSQL internal functions and exceeded its deadline. System and extension routines, ownership, grants, deployment-specific rules and runtime queries are outside the retained report. No migration or index was applied.

- [Raw SQLippy findings](findings.jsonl)
- [Foreign keys verified in production](unindexed_foreign_keys.tsv)
- [Reproduction commands and exact dependencies](reproduce/README.md)
