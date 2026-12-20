"""The worker image: one small, non-root image that runs any labapi worker.

These tests read the files, so they need no Docker. They pin the rules that matter:
a pinned base (never "latest"), a non-root user, no secrets or local state baked in, and
a `just` recipe that builds the image and loads it into this repo's own cluster only.
"""

import re

from labapi.testing import ROOT
from test_k8s_wiring import recipe_lines

DOCKERFILE = ROOT / "Dockerfile"
DOCKERIGNORE = ROOT / ".dockerignore"


def dockerfile() -> str:
    return DOCKERFILE.read_text()


def test_every_base_image_is_pinned_to_an_exact_version() -> None:
    images = re.findall(r"^(?:FROM|COPY --from=)\s*(?:--platform=\S+\s+)?(\S+)", dockerfile(), re.M)
    assert images, "no base image found"
    for image in images:
        if image in {"build", "runtime"}:
            continue
        assert ":" in image and not image.endswith(":latest"), image
        assert re.search(r":\d", image), f"{image} must carry an exact version tag"


def test_the_image_runs_as_a_non_root_user() -> None:
    users = re.findall(r"^USER\s+(\S+)", dockerfile(), re.M)
    assert users, "no USER line"
    assert users[-1] not in {"root", "0"}


def test_the_lockfile_decides_the_dependencies() -> None:
    text = dockerfile()
    assert "uv sync" in text and "--frozen" in text
    assert "--no-dev" in text


def test_workers_start_with_python_dash_m() -> None:
    text = dockerfile()
    assert re.search(r'^ENTRYPOINT \["python", "-m"\]', text, re.M)
    assert re.search(r'^CMD \["labapi\.consumer"\]', text, re.M)


def test_local_state_and_secrets_stay_out_of_the_build_context() -> None:
    ignored = {line.strip() for line in DOCKERIGNORE.read_text().splitlines() if line.strip()}
    for needed in [".git", ".venv", "node_modules", ".kube", ".lab", ".env", "**/.env"]:
        assert needed in ignored, f"{needed} must be in .dockerignore"


def test_the_image_recipes_use_this_repos_cluster_only() -> None:
    build = recipe_lines("image-build")
    assert any("docker build" in line and "dwl-labapi:dev" in line for line in build)
    load = recipe_lines("kube-load-image")
    assert any(
        "kind load docker-image" in line and "dwl-labapi:dev" in line and "--name dwl" in line
        for line in load
    )
