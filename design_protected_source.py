"""Stage one independently reviewed source for a future Home job."""
import argparse
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
import time
from uuid import UUID

from design_protected_contract import VERSION, canonical, source_from
from design_protected_handoff import MASTER, ApprovedSource
from design_protected_native import HOME, MASTER_PATH, png


def stage(opts, home=HOME, master=MASTER_PATH):
    output = str(UUID(opts.output))
    if not (opts.source_verified and opts.rights_confirmed and opts.available_in_project):
        raise ValueError("Confirm identity, permitted use and exact project availability first")
    if not (home / "signing.key").is_file() or (home / "approved.json").exists():
        raise ValueError("Install the host and finish any prior approval first")
    if sha256(master.read_bytes()).hexdigest() != MASTER:
        raise ValueError("Design master revision changed")
    raw = opts.original.read_bytes()
    png(raw, "RGB")
    source = ApprovedSource(output, opts.title, opts.subject, opts.source_ref, opts.rights_note,
                            MASTER, sha256(raw).hexdigest())
    approval = dict(version=VERSION, issued=int(time.time()), source=asdict(source),
                    source_verified=True, rights_confirmed=True)
    source_from(approval)
    destination = home / output
    destination.mkdir()
    with (destination / "original.png").open("xb") as f:
        f.write(raw)
    with (home / "approved.json").open("xb") as f:
        f.write(canonical(approval))
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("output", "title", "subject", "source-ref", "rights-note"):
        parser.add_argument("--" + field, required=True)
    parser.add_argument("--original", type=Path, required=True)
    for flag in ("source-verified", "rights-confirmed", "available-in-project"):
        parser.add_argument("--" + flag, action="store_true", required=True)
    print("Staged source for", stage(parser.parse_args()))
