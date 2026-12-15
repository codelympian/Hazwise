from enum import StrEnum


class Role(StrEnum):
    """The three roles from the spec.

    admin    — manages users and (later) risk rules for their own org
    reviewer — reviews extractions and job assessments
    engineer — uploads documents, asks questions, creates assessments
    """

    ADMIN = "admin"
    REVIEWER = "reviewer"
    ENGINEER = "engineer"


def sees_usage(role: Role) -> bool:
    """Model, token and cost figures are for admins only (ADR-075). Everyone else gets
    the answer, the finding or the extraction without them, from the API itself."""
    return role == Role.ADMIN
