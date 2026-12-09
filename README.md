# OfficeSearch

OfficeSearch helps support and operations teams find the right knowledge-base article. It uses SQLite full-text search to rank text matches, keep quoted phrases together, and make edited articles searchable without rebuilding the index.

## Run the sample

Use Python 3.12 with SQLite FTS5 enabled. OfficeSearch uses the standard library.

~~~sh
python app.py serve
~~~

Open [the local search workbench](http://127.0.0.1:8202/). Select one of the built-in queries, inspect its highlighted excerpts, and open an article to check the surrounding text. Quoting words searches for a phrase.

## Index a local collection

Save a file at `knowledge/remote.md` with this content.

~~~markdown
# Remote access guide

To request access to the remote network, use the support portal.
~~~

~~~sh
python app.py index --db knowledge.sqlite --source knowledge
python app.py search --db knowledge.sqlite "remote network"
python app.py verify --db knowledge.sqlite
python app.py serve --db knowledge.sqlite
~~~

Indexing accepts UTF-8 Markdown and plain text. If the first nonblank line is a level-one Markdown heading, it becomes the title. Other documents use the filename. Run the same index command again to see unchanged counts. Edit the file and rerun indexing to see its new text in search, or remove it from the source directory and rerun to clear the index entry. Each database tracks one source directory.

## Search and ranking

SQLite FTS5 maintains the inverted index. The query parser groups words in double quotes as phrases. An unquoted multiword query can match terms separated by other words. BM25 gives a title match six times the weight of a body match. Smaller SQLite BM25 scores rank first, with document IDs breaking exact ties. Search accepts up to 180 characters and 24 terms or phrases. Results contain marked and unmarked text fragments for highlighting.

The application runs on loopback and searches local files. The HTTP service reads the selected database. Use the index command to import edits. A source can contain up to 256 Markdown or text documents, with a 64 KiB limit per document and an 8 MiB limit across document contents. The index skips hidden and symlinked entries inside the source.

| Route | Result |
|---|---|
| `GET /api/corpus` | Collection label, article count, and example queries |
| `GET /api/search?q=...&limit=12` | Ranked hits with excerpt fragments |
| `GET /api/doc?id=...` | Article detail for a result ID |

## Checks

~~~sh
python -m unittest discover -s tests -v
node --check web/app.js
~~~

Tests exercise real SQLite phrase matching, title weighting, incremental updates, removals, and the CLI. GitHub CI also checks the demo over loopback HTTP.

[Engineering walkthrough](ENGINEERING.md) covers a reproducible comparison, the expected evidence, and the model boundary.

The verify command checks SQLite structure and FTS5 postings against their external document table. It reports the indexed document count on success and leaves a failed index available for investigation. It opens the existing database under a transaction and rolls the check back. [SQLite FTS5 integrity-check](https://www.sqlite.org/fts5.html#the_integrity_check_command)
