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


def sees_technical_details(role: Role, preference: bool) -> bool:
    """Chunks, token counts, model names and cost (ADR-075, ADR-090): admins always see
    them; anyone else only with their own "Show technical details" preference on. The
    API leaves them out otherwise, so they never reach the browser."""
    return role == Role.ADMIN or preference
