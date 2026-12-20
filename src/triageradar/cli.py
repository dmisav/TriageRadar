"""Command-line entry point."""

import argparse
import asyncio
import json
import os
import shlex
import subprocess
import webbrowser
from pathlib import Path

from triageradar.config import TeamConfig, load_config, redact_secrets
from triageradar.models.digest import DigestDocument
from triageradar.pipeline import run
from triageradar.triage import deterministic_fallback, requires_fallback, write_html
from triageradar.triage import load as load_triage


def main() -> int:
    parser = argparse.ArgumentParser(prog="triageradar")
    subparsers = parser.add_subparsers(dest="command", required=True)
    validate = subparsers.add_parser("validate")
    validate.add_argument("config", type=Path)
    render = subparsers.add_parser("render")
    render.add_argument("--from", dest="digest_path", type=Path, required=True)
    triage_validate = subparsers.add_parser("triage-validate")
    triage_validate.add_argument("triage_path", type=Path)
    triage_render = subparsers.add_parser("triage-render")
    triage_render.add_argument("--from", dest="triage_path", type=Path, required=True)
    triage_render.add_argument("--output", type=Path, required=True)
    run_parser = subparsers.add_parser("run")
    run_parser.add_argument("--config", type=Path, required=True)
    run_parser.add_argument("--output-dir", type=Path, required=True)
    run_parser.add_argument("--run-id", default="local-run")
    run_parser.add_argument(
        "--with-ai",
        action="store_true",
        help="invoke the configured external triage agent after generating the digest",
    )
    run_parser.add_argument(
        "--open",
        action="store_true",
        dest="open_report",
        help="open the generated HTML report in the default browser (default)",
    )
    run_parser.add_argument(
        "--no-open",
        action="store_false",
        dest="open_report",
        help="do not open the generated HTML report",
    )
    run_parser.set_defaults(open_report=True)
    subparsers.add_parser("init")
    args = parser.parse_args()

    if args.command == "validate":
        try:
            load_config(args.config)
        except (OSError, ValueError) as exc:
            print(f"invalid configuration: {redact_secrets(str(exc))}")
            return 2
        print(f"valid: {args.config}")
        return 0
    if args.command == "render":
        digest = DigestDocument.model_validate_json(args.digest_path.read_text(encoding="utf-8"))
        print(json.dumps(digest.model_dump(mode="json"), indent=2))
        return 0
    if args.command == "triage-validate":
        load_triage(args.triage_path)
        print(f"valid: {args.triage_path}")
        return 0
    if args.command == "triage-render":
        document = load_triage(args.triage_path)
        write_html(document, args.output)
        print(f"wrote {args.output}")
        return 0
    if args.command == "run":
        try:
            config = load_config(args.config)
            digest = asyncio.run(run(config, args.output_dir, args.run_id))
            if args.with_ai:
                _run_ai_triage(
                    config, args.config, args.output_dir, digest
                )
            if args.open_report:
                report_name = (
                    f"triage-{digest.generated_at.date().isoformat()}.html"
                    if args.with_ai
                    else "digest.html"
                )
                report_path = (args.output_dir / report_name).resolve()
                if not webbrowser.open_new_tab(report_path.as_uri()):
                    raise RuntimeError(f"unable to open report in browser: {report_path}")
                print(f"opened {report_path}")
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
            print(f"run failed: {redact_secrets(str(exc))}")
            return 2
        print(f"wrote {len(digest.sections)} sections to {args.output_dir}")
        return 0
    if args.command == "init":
        print("init scaffolding is reserved for Phase 4")
        return 0
    return 2


def _run_ai_triage(
    config: TeamConfig, config_path: Path, output_dir: Path, digest: DigestDocument
) -> None:
    """Invoke an explicitly configured external agent and validate its artifact."""
    command_template = os.environ.get("TRIAGERADAR_AI_COMMAND")
    if not command_template:
        raise ValueError(
            "--with-ai requires TRIAGERADAR_AI_COMMAND; "
            "use the triage-radar Copilot skill or configure an agent command"
        )
    digest_path = output_dir / "digest.json"
    triage_date = digest.generated_at.date().isoformat()
    triage_path = output_dir / f"triage-{triage_date}.json"
    command = [
        argument.format(
            config=str(config_path),
            digest=str(digest_path),
            output=str(triage_path),
        )
        for argument in shlex.split(command_template)
    ]
    command.extend(
        [
            "--config",
            str(config_path),
            "--digest",
            str(digest_path),
            "--output",
            str(triage_path),
        ]
    )
    timeout = float(os.environ.get("TRIAGERADAR_AI_TIMEOUT_SECONDS", "900"))
    try:
        completed = subprocess.run(command, timeout=timeout, check=False)
        if completed.returncode != 0:
            raise RuntimeError(f"AI triage command failed with exit code {completed.returncode}")
        document = load_triage(triage_path)
        if requires_fallback(document, config.ai_triage.fallback_confidence_threshold):
            raise ValueError("one or more triage rows failed the confidence gate")
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        if not config.ai_triage.fallback_on_schema_error:
            raise
        document = deterministic_fallback(
            digest, digest_path, f"{type(exc).__name__}: {exc}"
        )
        triage_path.write_text(document.model_dump_json(indent=2), encoding="utf-8")
        print(f"AI triage gated; wrote deterministic fallback: {redact_secrets(str(exc))}")
    write_html(document, output_dir / f"triage-{triage_date}.html")


if __name__ == "__main__":
    raise SystemExit(main())
