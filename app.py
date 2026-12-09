"""Index local help documents, run searches, and serve the loopback workbench."""

import argparse
from contextlib import ExitStack, closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlsplit

from sample import ARTICLES, EXAMPLES
from searchcore import connect, document_count, get_document, index_directory, replace_documents, search, text_document, verify_index

WEB = Path(__file__).resolve().parent / "web"
ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
}


def install_example(connection):
    replace_documents(
        connection, "fictional sample",
        (text_document(slug, article.encode()) for slug, article in ARTICLES.items()),
    )


class LocalSearch(ThreadingHTTPServer):
    def __init__(self, port, database, sample):
        self.database = database
        self.sample = sample
        super().__init__(("127.0.0.1", port), ReadHandler)


class ReadHandler(BaseHTTPRequestHandler):
    def respond(self, status, payload, content_type="application/json; charset=utf-8"):
        body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        try:
            path = urlsplit(self.path)
            if path.path in ASSETS:
                filename, content_type = ASSETS[path.path]
                self.respond(200, (WEB / filename).read_bytes(), content_type)
                return
            if path.path not in {"/api/corpus", "/api/search", "/api/doc"}:
                self.respond(404, {"error": "This route does not exist."})
                return
            if len(path.query) > 2400:
                raise ValueError("The request query is too long.")
            params = parse_qs(path.query, keep_blank_values=True, strict_parsing=True, max_num_fields=3)
            if any(len(values) != 1 for values in params.values()):
                raise ValueError("Each query field can appear once.")
            values = {name: value[0] for name, value in params.items()}
            with closing(connect(self.server.database, read_only=True)) as connection:
                if path.path == "/api/corpus" and not values:
                    sample = self.server.sample
                    self.respond(200, {
                        "documents": document_count(connection),
                        "label": "the sample knowledge base" if sample else "your local index",
                        "examples": EXAMPLES if sample else [],
                    })
                elif path.path == "/api/search" and "q" in values and set(values) <= {"q", "limit"}:
                    size = values.get("limit", "12")
                    if not size.isascii() or not size.isdecimal() or len(size) > 2:
                        raise ValueError("Return between 1 and 24 documents.")
                    self.respond(200, search(connection, values["q"], int(size)))
                elif path.path == "/api/doc" and set(values) == {"id"}:
                    result = get_document(connection, values["id"])
                    if result is None:
                        self.respond(404, {"error": "No document matches this ID."})
                    else:
                        self.respond(200, result)
                else:
                    raise ValueError("Provide the query fields for this endpoint.")
        except ValueError as error:
            self.respond(400, {"error": str(error)})
        except (OSError, sqlite3.Error) as error:
            self.log_error("Read failed: %s", error)
            if not isinstance(error, (BrokenPipeError, ConnectionResetError)):
                self.respond(503, {"error": "The local index or asset is unavailable."})


def serve(port, database):
    if not 1 <= port <= 65535:
        raise ValueError("Choose a port from 1 to 65535.")
    sample = database is None
    with ExitStack() as stack:
        if sample:
            folder = stack.enter_context(TemporaryDirectory(prefix="officesearch-example-"))
            database = Path(folder) / "sample.sqlite"
            with closing(connect(database)) as connection:
                install_example(connection)
        else:
            with closing(connect(database, read_only=True)):
                pass
        server = stack.enter_context(LocalSearch(port, database, sample))
        print(f"OfficeSearch is available at http://127.0.0.1:{port}/", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    ingestion = commands.add_parser("index", help="Import a Markdown or text collection.")
    ingestion.add_argument("--db", required=True, type=Path)
    ingestion.add_argument("--source", required=True, type=Path)
    lookup = commands.add_parser("search", help="Search a saved index.")
    lookup.add_argument("--db", required=True, type=Path)
    lookup.add_argument("--limit", type=int, default=12)
    lookup.add_argument("query")
    audit = commands.add_parser("verify", help="Check a persisted index against its underlying documents.")
    audit.add_argument("--db", required=True, type=Path)
    demo = commands.add_parser("demo", help="Search fictional help articles.")
    demo.add_argument("query", nargs="?", default=EXAMPLES[0]["query"])
    web = commands.add_parser("serve", help="Start the local read-only workbench.")
    web.add_argument("--db", type=Path)
    web.add_argument("--port", type=int, default=8202)
    args = parser.parse_args()
    try:
        if args.command == "serve":
            serve(args.port, args.db)
            return 0
        if args.command == "index":
            with closing(connect(args.db)) as connection:
                report = index_directory(connection, args.source)
        elif args.command == "search":
            with closing(connect(args.db, read_only=True)) as connection:
                report = search(connection, args.query, args.limit)
        elif args.command == "verify":
            with closing(connect(args.db, must_exist=True)) as connection:
                report = verify_index(connection)
        else:
            with closing(connect(":memory:")) as connection:
                install_example(connection)
                report = search(connection, args.query)
        print(json.dumps(report, indent=2))
        return 0
    except (OSError, ValueError, sqlite3.Error) as error:
        print(f"OfficeSearch: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
