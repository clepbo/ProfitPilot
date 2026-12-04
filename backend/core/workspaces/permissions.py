"""Role permission matrix, from the PRD's user roles table.

| Role    | PRD wording                                                  |
|---------|--------------------------------------------------------------|
| Owner   | Manage business workspace, datasets, reports and team access |
| Manager | View reports and perform permitted reporting activities      |
| Analyst | Upload data, manage datasets and generate reports            |
| Viewer  | View authorized dashboards and reports                       |

Every workspace endpoint declares the one permission it needs, and the
server checks it on every request (core.workspaces.access). The frontend
only uses the list to hide buttons.
"""

from __future__ import annotations

from enum import StrEnum

from core.models import Role


class Perm(StrEnum):
    VIEW_WORKSPACE = "view_workspace"  # see the business, its members and dashboards
    VIEW_REPORTS = "view_reports"
    GENERATE_REPORTS = "generate_reports"  # run reports, export PDF/Excel
    MANAGE_DATASETS = "manage_datasets"  # upload, map, confirm, delete datasets
    MANAGE_MEMBERS = "manage_members"  # invite, change roles, remove
    MANAGE_BUSINESS = "manage_business"  # rename, currency, timezone
    VIEW_AUDIT_LOG = "view_audit_log"


_VIEW = {Perm.VIEW_WORKSPACE, Perm.VIEW_REPORTS}

MATRIX: dict[str, frozenset[Perm]] = {
    Role.OWNER: frozenset(Perm),
    Role.MANAGER: frozenset(_VIEW | {Perm.GENERATE_REPORTS}),
    Role.ANALYST: frozenset(_VIEW | {Perm.GENERATE_REPORTS, Perm.MANAGE_DATASETS}),
    Role.VIEWER: frozenset(_VIEW),
}


def allows(role: str, perm: Perm) -> bool:
    return perm in MATRIX.get(role, frozenset())


def permissions_of(role: str) -> list[str]:
    return sorted(p.value for p in MATRIX.get(role, frozenset()))
