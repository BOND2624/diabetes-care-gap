"""Shared request dependencies."""

from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Query
from sqlalchemy.orm import Session

from app.access.identity import Principal
from app.access.roles import (
    admin_only,
    any_signed_in_user,
    campaign_planner,
    coordinator_or_admin,
    get_principal,
    require_permission,
    worklist_supervisor,
    worklist_worker,
)
from app.core.database import DbDependency

DbSession = Annotated[Session, DbDependency]
SignedInUser = Annotated[Principal, Depends(get_principal)]
AnyRole = Annotated[Principal, Depends(any_signed_in_user)]
CoordinatorOrAdmin = Annotated[Principal, Depends(coordinator_or_admin)]
AdminOnly = Annotated[Principal, Depends(admin_only)]
CampaignPlanner = Annotated[Principal, Depends(campaign_planner)]
WorklistSupervisor = Annotated[Principal, Depends(worklist_supervisor)]
WorklistWorker = Annotated[Principal, Depends(worklist_worker)]


def _allowed(*permissions: str) -> object:
    """Any one of `permissions` is enough."""
    return Annotated[Principal, Depends(require_permission(*permissions))]


# One per permission in app/access/permissions.py; the screens' endpoints use these.
CanViewDashboard = _allowed("view_dashboard")
CanViewCampaigns = _allowed("view_campaigns")
CanEditCampaigns = _allowed("edit_campaigns")
CanRunCampaigns = _allowed("run_campaigns")
CanViewPatients = _allowed("view_patients")
CanAddPatients = _allowed("add_patients")
CanUpdateCareGaps = _allowed("update_care_gaps")
CanViewConversations = _allowed("view_conversations")
CanViewWorklist = _allowed("view_worklist")
CanClaimWorklist = _allowed("claim_worklist")
CanManageWorklist = _allowed("manage_worklist")
CanViewAppointments = _allowed("view_appointments")
CanManageAppointments = _allowed("manage_appointments")


@dataclass(frozen=True)
class PageParameters:
    page: int
    page_size: int


def page_parameters(
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 50,
) -> PageParameters:
    return PageParameters(page, page_size)


Paging = Annotated[PageParameters, Depends(page_parameters)]
