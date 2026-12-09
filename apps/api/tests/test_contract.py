"""The committed OpenAPI file must match what the code serves."""

from labapi.contract import render
from labapi.testing import ROOT

CONTRACT = ROOT / "packages" / "contracts" / "openapi.json"


def test_committed_contract_matches_the_code() -> None:
    assert CONTRACT.exists(), "contract missing. Run: just contract"
    assert CONTRACT.read_text() == render(), (
        "packages/contracts/openapi.json is out of date. "
        "Run `just contract` (and `just gen-client`), then commit the result."
    )
