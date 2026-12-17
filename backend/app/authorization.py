from dataclasses import dataclass, field

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from .models import MailboxGrant


@dataclass
class MailboxAccess:
    permissions: dict[str, dict[str, bool]] = field(default_factory=dict)
    roles: dict[str, set[str]] = field(default_factory=dict)
    aggregate_mailbox_ids: set[str] = field(default_factory=set)

    @property
    def view_ids(self) -> set[str]:
        return {
            mailbox_id for mailbox_id, permission in self.permissions.items()
            if permission["canViewMail"]
        }

    @property
    def acknowledge_ids(self) -> set[str]:
        return {
            mailbox_id for mailbox_id, permission in self.permissions.items()
            if permission["canAcknowledge"]
        }

    @property
    def reopen_ids(self) -> set[str]:
        return {
            mailbox_id for mailbox_id, permission in self.permissions.items()
            if permission["canReopen"]
        }

    @property
    def history_all_ids(self) -> set[str]:
        return {
            mailbox_id for mailbox_id, roles in self.roles.items()
            if "supervisor" in roles or "admin" in roles
        } & self.view_ids

    @property
    def history_own_ids(self) -> set[str]:
        return {
            mailbox_id for mailbox_id, roles in self.roles.items()
            if "engineer" in roles
        } & self.view_ids

    @property
    def can_configure(self) -> bool:
        return any(
            permission["canConfigure"]
            for permission in self.permissions.values()
        )

    @property
    def can_view_aggregate(self) -> bool:
        return bool(self.aggregate_mailbox_ids)

    @property
    def can_view_history(self) -> bool:
        return bool(self.history_all_ids or self.history_own_ids)


def resolve_mailbox_access(session: Session, user: dict) -> MailboxAccess:
    tenant_id = user["tid"]
    user_id = user["oid"]
    group_ids = user.get("groups", [])
    if not isinstance(group_ids, list):
        group_ids = []
    group_ids = [group_id for group_id in group_ids if isinstance(group_id, str)]

    principals = [and_(MailboxGrant.principal_type == "user", MailboxGrant.principal_id == user_id)]
    if group_ids:
        principals.append(and_(
            MailboxGrant.principal_type == "group",
            MailboxGrant.principal_id.in_(group_ids),
        ))
    grants = session.scalars(
        select(MailboxGrant).where(
            MailboxGrant.tenant_id == tenant_id,
            MailboxGrant.enabled.is_(True),
            or_(*principals),
        )
    ).all()

    access = MailboxAccess()
    for grant in grants:
        if grant.role == "management_tv":
            if grant.can_view_mail:
                access.aggregate_mailbox_ids.add(grant.mailbox_id)
            continue

        permission = access.permissions.setdefault(grant.mailbox_id, {
            "canViewMail": False,
            "canAcknowledge": False,
            "canReopen": False,
            "canExport": False,
            "canConfigure": False,
        })
        access.roles.setdefault(grant.mailbox_id, set()).add(grant.role)
        permission["canViewMail"] |= grant.can_view_mail
        permission["canAcknowledge"] |= grant.can_acknowledge and grant.role in {
            "engineer", "supervisor", "admin",
        }
        permission["canReopen"] |= grant.can_reopen and grant.role in {"supervisor", "admin"}
        permission["canExport"] |= grant.can_export
        permission["canConfigure"] |= grant.can_configure and grant.role == "admin"

    return access
