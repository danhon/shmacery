"""Serve the offline workbench for explicitly configured grammar files."""

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import IPv4Address, IPv4Network
import json
from pathlib import Path
from threading import Lock
from urllib.parse import parse_qs, urlsplit

import tracery

from .compiler import GenerationError, load_config, load_grammar, read_json5
from .engine import DraftFormat, REPORT_DRAWS, REPORT_SEED, Workbench


ASSETS = Path(__file__).with_name("assets")
DEMO_CONFIG = ASSETS / "demo" / "projects.json5"


def family_formats(compiled, focus, project):
    choices = compiled.rules.get(focus) if isinstance(focus, str) else None
    if isinstance(choices, str):
        choices = [choices]
    if not isinstance(choices, list) or not choices:
        raise GenerationError(f"Choose a nonempty focus rule for {project}")
    formats = {}
    for choice in choices:
        invalid = f"Use direct family tags such as #farewell# in {focus} for {project}"
        if not isinstance(choice, str):
            raise GenerationError(invalid)
        sections, errors = tracery.parse(choice)
        if errors or len(sections) != 1 or sections[0]["type"] != 1:
            raise GenerationError(invalid)
        try:
            tag = tracery.parse_tag(sections[0]["raw"])
        except Exception as error:
            # The pinned parser raises a plain Exception for malformed tags.
            raise GenerationError(invalid) from error
        family = tag["symbol"]
        if tag["preactions"] or tag["modifiers"] or family not in compiled.rules:
            raise GenerationError(invalid)
        if family in {"auto", "other"}:
            raise GenerationError(f"{family} is a reserved format name in {focus} for {project}")
        title = family.replace("_", " ").replace("-", " ").capitalize()
        formats[family] = DraftFormat(title, {focus: [choice]})
    return formats


def projects(config):
    benches = {}
    for name, settings in read_json5(config).items():
        compiled = load_config(config, name)
        group = settings.get("comparison_group")
        if group is not None and (not compiled.threaded or not isinstance(group, str) or not group.strip()):
            raise GenerationError(f"Set threaded to true and name a comparison group for {name}")
        focus = settings.get("focus_rule")
        formats = family_formats(compiled, focus, name) if focus is not None else {}
        benches[name] = Workbench(compiled, title=name.replace("-", " ").title(), formats=formats,
                                  comparison_group=group, focus_rule=focus)
    return benches


def comparison_members(benches, project):
    group = benches[project].comparison_group
    return [key for key, bench in benches.items() if group and bench.comparison_group == group]


def compare_drafts(benches, project, seed, format_id, fit_only):
    members = comparison_members(benches, project)
    if len(members) < 2:
        raise GenerationError("Choose a comparison group with at least two projects.")
    drafts = []
    for key in members:
        bench = benches[key]
        if format_id != "auto" and format_id not in bench.formats:
            raise GenerationError(f"{bench.title} has no {format_id} family. Choose a family shared by the group.")
        draft = bench.draft(seed, format_id, fit_only)
        drafts.append({"project": key, "title": bench.title, "parts": draft["parts"]})
    opening = None
    if all(row["parts"] for row in drafts) and len({row["parts"][0] for row in drafts}) == 1:
        opening = drafts[0]["parts"][0]
        for row in drafts:
            row["parts"] = row["parts"][1:]
    return {"seed": seed, "shared_opening": opening, "drafts": drafts}


def handler_for(workbenches, default, samples):
    assets = {
        "/": ("text/html; charset=utf-8", "index.html"),
        "/workbench.css": ("text/css; charset=utf-8", "workbench.css"),
        "/workbench.js": ("text/javascript; charset=utf-8", "workbench.js"),
        "/headline/": ("text/html; charset=utf-8", "headline.html"),
        "/headline.css": ("text/css; charset=utf-8", "headline.css"),
        "/headline.js": ("text/javascript; charset=utf-8", "headline.js"),
    }
    assets = {route: (media, (ASSETS / filename).read_bytes()) for route, (media, filename) in assets.items()}
    choices = {name: item.title for name, item in workbenches.items()}
    documents = {}
    document_lock = Lock()

    def grammar_document(project, workbench):
        with document_lock:
            if project not in documents:
                policy = workbench.policy
                documents[project] = {
                    "project": project, "default_project": default, "projects": choices,
                    "can_compare": len(comparison_members(workbenches, project)) >= 2,
                    "focus_rule": workbench.focus_rule,
                    "title": workbench.title, "threaded": workbench.threaded,
                    "presentation": workbench.presentation,
                    "policy": {"limit": policy.limit, "unit": policy.unit,
                               "target": policy.target, "reply": bool(policy.reply)},
                    "revision": workbench.revision, "default_format": workbench.default_format,
                    "formats": {name: format.title for name, format in workbench.formats.items()},
                    "source": workbench.source, "lint": workbench.lint(),
                    "report": workbench.report(REPORT_SEED, samples),
                }
            return documents[project]

    class Handler(BaseHTTPRequestHandler):
        def send_content(self, status, media, body):
            self.send_response(status)
            self.send_header("Content-Type", media)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy",
                             "default-src 'self'; object-src 'none'; base-uri 'none'; "
                             "form-action 'none'; frame-ancestors 'none'; style-src 'self' 'unsafe-inline'")
            self.end_headers()
            self.wfile.write(body)

        def send_json(self, data, status=200):
            self.send_content(status, "application/json; charset=utf-8",
                              json.dumps(data, ensure_ascii=False).encode("utf-8"))

        def do_GET(self):
            request = urlsplit(self.path)
            if request.path in assets:
                self.send_content(200, *assets[request.path])
                return
            if request.path not in {"/api/grammar", "/api/draft", "/api/compare"}:
                self.send_json({"error": "Page not found."}, 404)
                return
            try:
                query = parse_qs(request.query, max_num_fields=6)
            except ValueError:
                self.send_json({"error": "Invalid query parameters."}, 400)
                return
            project = query.get("project", [default])[0]
            workbench = workbenches.get(project)
            if workbench is None:
                self.send_json({"error": "Choose a configured grammar."}, 400)
                return
            if request.path == "/api/grammar":
                self.send_json(grammar_document(project, workbench))
                return
            try:
                seed = int(query.get("seed", [str(REPORT_SEED)])[0])
                format_id = query.get("format", ["auto"])[0]
                fit = query.get("fit", ["0"])[0]
                if not 0 <= seed < 2**32 or format_id not in {"auto", *workbench.formats} or fit not in {"0", "1"}:
                    raise ValueError
            except ValueError:
                self.send_json({"error": "Choose a known format and a seed from 0 to 4294967295."}, 400)
                return
            try:
                if request.path == "/api/compare":
                    self.send_json(compare_drafts(workbenches, project, seed, format_id, fit == "1"))
                else:
                    self.send_json(workbench.draft(seed, format_id, fit == "1"))
            except GenerationError as error:
                self.send_json({"error": str(error)}, 422)

    return Handler


def main(*, default_config=DEMO_CONFIG, build_projects=projects, build_standalone=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bind", default="127.0.0.1", type=IPv4Address)
    parser.add_argument("--port", default=38480, type=int)
    source = parser.add_mutually_exclusive_group(required=default_config is None)
    source.add_argument("--config", type=Path, help="JSON5 project manifest (defaults to the bundled demo)")
    source.add_argument("--grammar", type=Path, help="A standalone JSON5 grammar file")
    parser.add_argument("--project", help="Default project from the manifest")
    parser.add_argument("--threaded", action="store_true", help="Split a standalone grammar's drafts by line")
    parser.add_argument("--samples", type=int, default=REPORT_DRAWS)
    args = parser.parse_args()
    if not (args.bind.is_loopback or args.bind in IPv4Network("100.64.0.0/10")):
        parser.error("Bind to localhost or a Tailscale IPv4 address.")
    if not 1 <= args.samples <= 50_000:
        parser.error("Choose 1–50,000 samples.")
    if args.threaded and args.grammar is None:
        parser.error("--threaded only applies to --grammar. Use threaded in the manifest for --config.")
    try:
        if args.grammar is not None:
            if build_standalone is None:
                compiled = load_grammar(args.grammar, threaded=args.threaded)
                workbenches = {"grammar": Workbench(compiled, title=args.grammar.stem)}
            else:
                workbenches = build_standalone(args.grammar, args.threaded)
        else:
            workbenches = build_projects(args.config or default_config)
    except GenerationError as error:
        parser.error(str(error))
    default = args.project or next(iter(workbenches), None)
    if default not in workbenches:
        parser.error("Choose a configured project.")
    with ThreadingHTTPServer((str(args.bind), args.port), handler_for(workbenches, default, args.samples)) as server:
        print(f"Shmacery on http://{args.bind}:{server.server_port}", flush=True)
        server.serve_forever()
