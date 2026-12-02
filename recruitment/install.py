"""Create Compose and environment files for a LinuxCK recruitment VM."""
import argparse
import os
import re
import secrets
from pathlib import Path


TEMPLATES = Path("/opt/linuxck-jobs")
DESTINATION = Path("/setup")
WORKER_SOURCES = {
    "worker-2": (
        "lever:geocomply-2:GeoComply",
        "lever:shopback-2:ShopBack",
        "smartrecruiters:KMSTechnology1:KMS Technology",
        "ashby:bjakcareer:Bjak",
    ),
    "worker-3": (
        "greenhouse:navervietnam:NAVER Vietnam",
        "greenhouse:axon:Axon",
        "smartrecruiters:Gameloft:Gameloft",
        "smartrecruiters:RenesasElectronics:Renesas Electronics",
        "ashby:dedale-intelligence:Dedale Intelligence",
    ),
    "worker-4": (
        "smartrecruiters:BoschGroup:Bosch Group",
        "smartrecruiters:Grab:Grab",
        "smartrecruiters:Endava:Endava",
    ),
}


def write_if_missing(path, contents):
    try:
        with path.open("x", encoding="utf-8") as stream:
            stream.write(contents)
    except FileExistsError:
        print(f"Kept {path.name}")
    else:
        print(f"Created {path.name}")


def main():
    role = os.environ["JOBS_INSTALL_ROLE"]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", help="The image reference to use in Compose")
    parser.add_argument("--ai-overlay", action="store_true", help="Write the in-place AI upgrade overlay")
    if role == "worker":
        parser.add_argument("--worker-id", choices=WORKER_SOURCES)
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/@-]*", args.image):
        parser.error("image must be a Docker image reference")
    if not DESTINATION.is_dir() or not os.path.ismount(DESTINATION):
        parser.error("bind-mount the installation directory at /setup")

    os.umask(0o077)
    if args.ai_overlay:
        name = "compose.ai.yaml"
        template = (TEMPLATES / name).read_text(encoding="utf-8")
        write_if_missing(DESTINATION / name, template.replace("@IMAGE@", args.image))
        return
    if role == "worker" and not args.worker_id:
        parser.error("--worker-id is required for a fresh worker installation")

    env_text = (TEMPLATES / "example.env").read_text(encoding="utf-8")
    env_text = env_text.replace("@IMAGE@", args.image)
    if role == "server":
        env_text = env_text.replace("@DB_PASSWORD@", secrets.token_hex(24))
        env_text = env_text.replace("@RABBIT_PASSWORD@", secrets.token_hex(24))
    else:
        env_text = env_text.replace("@WORKER_ID@", args.worker_id)
        env_text = env_text.replace("@SOURCES@", ",".join(WORKER_SOURCES[args.worker_id]))

    write_if_missing(DESTINATION / "compose.yaml", (TEMPLATES / "compose.yaml").read_text(encoding="utf-8"))
    write_if_missing(DESTINATION / ".env", env_text)


if __name__ == "__main__":
    main()
