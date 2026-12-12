from enum import StrEnum

class ProvenanceEventCreateKind(StrEnum):
    CI_PASSED = "ci_passed"
    COMMIT = "commit"
    DEPLOYED = "deployed"
    PR_OPENED = "pr_opened"
    REVIEW_APPROVED = "review_approved"
    RUN_STARTED = "run_started"

    def __str__(self) -> str:
        return str(self.value)
