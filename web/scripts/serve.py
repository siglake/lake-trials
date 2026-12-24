#!/usr/bin/env python3
"""Serve web/site as its deployment does: the headers of its _headers file, the redirects of its _redirects file if it has one, and 404.html for what is not there.

    python3 web/scripts/serve.py
    python3 web/scripts/serve.py --bind 0.0.0.0 --port 8792
"""
import argparse
import fnmatch
import functools
import http.server
import os

SITE = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "site"))


def rules(path):
    """A _headers file: a pattern of paths, then its headers indented under it."""
    found = []
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            if not line[0].isspace():
                found.append((line.strip(), []))
            elif found:
                name, _, value = line.strip().partition(":")
                found[-1][1].append((name.strip(), value.strip()))
    return found


def redirects(path):
    """A _redirects file: a path, where it leads and the status, a line each. A path may end in a splat, given back as :splat."""
    found = []
    if os.path.exists(path):
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                parts = line.split()
                if len(parts) >= 2 and not parts[0].startswith("#"):
                    found.append((parts[0], parts[1], int(parts[2]) if len(parts) > 2 else 302))
    return found


class Handler(http.server.SimpleHTTPRequestHandler):
    headers_for = []
    redirected = []

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        # A redirect is followed whether or not a file is at the path, and the two files of rules are not served.
        for source, target, status in self.redirected:
            if source == path or (source.endswith("*") and path.startswith(source[:-1])):
                self.send_response(status)
                self.send_header("Location", target.replace(":splat", path[len(source) - 1:]) if source.endswith("*") else target)
                self.send_header("Content-Length", "0")
                http.server.SimpleHTTPRequestHandler.end_headers(self)
                return
        local = self.translate_path(path)
        if path in ("/_headers", "/_redirects") or not os.path.exists(local) or (os.path.isdir(local) and not os.path.exists(os.path.join(local, "index.html"))):
            with open(os.path.join(SITE, "404.html"), "rb") as handle:
                body = handle.read()
            self.send_response(404)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        super().do_GET()

    def end_headers(self):
        path = self.path.split("?", 1)[0]
        for pattern, headers in self.headers_for:
            if fnmatch.fnmatchcase(path, pattern):
                for name, value in headers:
                    self.send_header(name, value)
        super().end_headers()


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8792)
    args = parser.parse_args()
    Handler.headers_for = rules(os.path.join(SITE, "_headers"))
    Handler.redirected = redirects(os.path.join(SITE, "_redirects"))
    server = http.server.ThreadingHTTPServer((args.bind, args.port), functools.partial(Handler, directory=SITE))
    print("serving %s on http://%s:%d/" % (SITE, args.bind, args.port), flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
