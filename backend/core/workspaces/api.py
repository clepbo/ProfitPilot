"""Business workspaces, members and invitations, mounted at /api.

    GET    /businesses                         my businesses (switcher)
    POST   /businesses                         create one; I become Owner
    GET    /b/{id}                             the business, my role and permissions
    PATCH  /b/{id}                             rename, currency, time zone (Owner)
    GET    /b/{id}/members                     members (+ open invitations for Owners)
    PATCH  /b/{id}/members/{mid}               change a role (Owner)
    DELETE /b/{id}/members/{mid}               remove someone, or leave
    POST   /b/{id}/invitations                 invite by email (Owner)
    POST   /b/{id}/invitations/{iid}/resend    new link and new expiry (Owner)
    DELETE /b/{id}/invitations/{iid}           revoke (Owner)
    GET    /b/{id}/audit                       activity log (Owner)
    GET    /onboarding                         industries and their setup questions
    GET    /b/{id}/profile                     what kind of business it is, its answers
    PUT    /b/{id}/profile                     set them (Owner)
    GET    /invitations                        open invitations addressed to me
    POST   /invitations/accept                 accept with the emailed token
    POST   /invitations/{iid}/accept           accept from inside the app
    POST   /invitations/{iid}/decline          decline

A business always keeps at least one Owner.

No `from __future__ import annotations` here: Ninja reads the annotations
through the @workspace wrapper, whose module globals do not have the schemas.
"""

import hashlib
import logging
import secrets
import uuid
from datetime import timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import HttpRequest
from django.utils import timezone
from ninja import Router, Status
from ninja.errors import HttpError

from core import profiles
from core.accounts import emails, ratelimit
from core.accounts.schemas import MessageOut
from core.accounts.security import verified_user
from core.models import AuditEvent, Business, Invitation, Membership, Role, User
from core.workspaces import tenancy
from core.workspaces.access import current_membership, workspace
from core.workspaces.audit import Action, record
from core.workspaces.permissions import Perm, allows, permissions_of
from core.workspaces.schemas import (
    AcceptTokenIn,
    AuditEventOut,
    BusinessIn,
    BusinessOut,
    BusinessPatch,
    IndustryOut,
    InvitationCreated,
    InvitationOut,
    InviteIn,
    MemberOut,
    MembersOut,
    MyInvitationOut,
    OnboardingOut,
    OptionOut,
    ProfileIn,
    ProfileOut,
    QuestionOut,
    RoleIn,
)
from modules import base
from modules.base import ProfileQuestion

router = Router(tags=["workspaces"], auth=verified_user)
security_log = logging.getLogger("profitpilot.security")

INVITE_INVALID = (
    "This invitation is invalid or has expired, or it was sent to a different email "
    "address. Sign in with the invited address, or ask for a new invitation."
)
LAST_OWNER = "A business needs at least one owner. Make someone else an owner first."


def _user(request: HttpRequest) -> User:
    return request.auth  # type: ignore[attr-defined, no-any-return]


def _hash(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def _business_out(business: Business, role: str) -> BusinessOut:
    return BusinessOut(
        id=business.id,
        name=business.name,
        currency=business.currency,
        timezone=business.timezone,
        role=role,
        permissions=permissions_of(role),
        industry=business.industry,
        onboarded=business.onboarded_at is not None,
    )


def _invitation_out(inv: Invitation) -> InvitationOut:
    return InvitationOut(
        id=inv.id,
        email=inv.email,
        role=inv.role,
        created_at=inv.created_at,
        expires_at=inv.expires_at,
        expired=inv.expires_at <= timezone.now(),
    )


def _lock_owners() -> int:
    """Lock the business's owner rows and count them, so two requests can't
    both remove 'another' owner and leave none."""
    return len(list(Membership.objects.select_for_update().filter(role=Role.OWNER)))


# --- Businesses -----------------------------------------------------------------


@router.get("/businesses", response=list[BusinessOut])
def list_businesses(request: HttpRequest) -> list[BusinessOut]:
    """Every business the user belongs to, for the switcher."""
    user = _user(request)
    with tenancy.scope(user_id=user.pk, user_email=user.email):
        memberships = (
            Membership.unscoped.select_related("business")
            .filter(user=user)
            .order_by("business__name", "business_id")
        )
        return [_business_out(m.business, m.role) for m in memberships]


@router.post("/businesses", response={201: BusinessOut})
def create_business(request: HttpRequest, payload: BusinessIn) -> Status[BusinessOut]:
    user = _user(request)
    ratelimit.hit(ratelimit.CREATE_BUSINESS_PER_USER, str(user.pk))
    business_id = uuid.uuid4()
    with tenancy.scope(business_id=business_id, user_id=user.pk, user_email=user.email):
        business = Business.objects.create(
            id=business_id,
            name=payload.name,
            currency=payload.currency,
            timezone=payload.timezone,
            created_by_id=user.pk,
        )
        Membership.objects.create(business=business, user=user, role=Role.OWNER)
        record(Action.BUSINESS_CREATED, actor_id=user.pk, business_id=business.id)
    security_log.info("business.created business=%s user=%s", business.id, user.pk)
    return Status(201, _business_out(business, Role.OWNER))


@router.get("/b/{business_id}", response=BusinessOut)
@workspace(Perm.VIEW_WORKSPACE)
def get_business(request: HttpRequest, business_id: uuid.UUID) -> BusinessOut:
    m = current_membership(request)
    return _business_out(m.business, m.role)


@router.patch("/b/{business_id}", response=BusinessOut)
@workspace(Perm.MANAGE_BUSINESS)
def update_business(
    request: HttpRequest, business_id: uuid.UUID, payload: BusinessPatch
) -> BusinessOut:
    m = current_membership(request)
    business = m.business
    changed = {
        field: value
        for field, value in payload.dict(exclude_none=True).items()
        if getattr(business, field) != value
    }
    if changed:
        for field, value in changed.items():
            setattr(business, field, value)
        business.save(update_fields=list(changed))
        record(
            Action.BUSINESS_UPDATED,
            actor_id=m.user_id,
            business_id=business.id,
            data={"fields": sorted(changed)},
        )
    return _business_out(business, m.role)


# --- Business profile (onboarding) -------------------------------------------------


def _question_out(q: ProfileQuestion) -> QuestionOut:
    return QuestionOut(
        key=q.key,
        label=q.label,
        help=q.help,
        type=q.type,
        options=[OptionOut(value=v, label=label) for v, label in q.options],
        ask_at=q.ask_at,
        required=q.required,
    )


def _profile_out(business: Business) -> ProfileOut:
    industry = base.get_industry(business.industry)
    return ProfileOut(
        industry=business.industry,
        industry_label=industry.label if industry else "",
        module_key=base.module_for_industry(business.industry).key,
        answers=profiles.profile_answers(business.industry, business.profile),
        terms=profiles.terms(business.industry),
        onboarded=business.onboarded_at is not None,
        questions=[_question_out(q) for q in profiles.questions(business.industry)],
    )


@router.get("/onboarding", response=OnboardingOut)
def onboarding(request: HttpRequest) -> OnboardingOut:
    """Every industry an owner can pick, with the words and questions for
    it. The same for everyone: no business data."""
    return OnboardingOut(
        industries=[
            IndustryOut(
                key=i.key,
                label=i.label,
                description=i.description,
                icon=i.icon,
                terms=profiles.terms(i.key),
                questions=[_question_out(q) for q in profiles.questions(i.key)],
            )
            for i in base.industries()
        ]
    )


@router.get("/b/{business_id}/profile", response=ProfileOut)
@workspace(Perm.VIEW_WORKSPACE)
def get_profile(request: HttpRequest, business_id: uuid.UUID) -> ProfileOut:
    return _profile_out(current_membership(request).business)


@router.put("/b/{business_id}/profile", response=ProfileOut)
@workspace(Perm.MANAGE_BUSINESS)
def set_profile(request: HttpRequest, business_id: uuid.UUID, payload: ProfileIn) -> ProfileOut:
    """Set what kind of business this is and the answers given. Answers not
    sent keep their stored value. Uploads already started keep the module
    they began with; new uploads use the one for the new industry."""
    m = current_membership(request)
    try:
        industry = profiles.clean_industry(payload.industry)
        answers = profiles.clean_answers(industry, payload.answers)
    except profiles.ProfileError as exc:
        raise HttpError(422, str(exc)) from exc
    business = Business.objects.select_for_update().get(id=m.business_id)
    before = business.industry
    business.industry = industry
    business.profile = {**(business.profile or {}), **answers}
    fields = ["industry", "profile"]
    if payload.complete and business.onboarded_at is None:
        business.onboarded_at = timezone.now()
        fields.append("onboarded_at")
    business.save(update_fields=fields)
    record(
        Action.PROFILE_UPDATED,
        actor_id=m.user_id,
        business_id=business.id,
        data={
            "industry": industry,
            "previous_industry": before,
            "answered": sorted(answers),
        },
    )
    return _profile_out(business)


# --- Members --------------------------------------------------------------------


@router.get("/b/{business_id}/members", response=MembersOut)
@workspace(Perm.VIEW_WORKSPACE)
def list_members(request: HttpRequest, business_id: uuid.UUID) -> MembersOut:
    m = current_membership(request)
    members = [
        MemberOut(
            id=x.id,
            user_id=x.user_id,
            email=x.user.email,
            full_name=x.user.full_name,
            role=x.role,
            joined_at=x.created_at,
            is_you=x.user_id == m.user_id,
        )
        for x in Membership.objects.select_related("user").order_by("created_at", "id")
    ]
    invitations: list[InvitationOut] = []
    if allows(m.role, Perm.MANAGE_MEMBERS):
        invitations = [
            _invitation_out(inv)
            for inv in Invitation.objects.filter(
                accepted_at__isnull=True, revoked_at__isnull=True
            ).order_by("-created_at")
        ]
    return MembersOut(members=members, invitations=invitations)


@router.patch("/b/{business_id}/members/{member_id}", response=MemberOut)
@workspace(Perm.MANAGE_MEMBERS)
def change_role(
    request: HttpRequest, business_id: uuid.UUID, member_id: int, payload: RoleIn
) -> MemberOut:
    me = current_membership(request)
    owners = _lock_owners()
    target = (
        Membership.objects.select_for_update().select_related("user").filter(id=member_id).first()
    )
    if target is None:
        raise HttpError(404, "Member not found.")
    old = target.role
    if old != payload.role:
        if old == Role.OWNER and owners <= 1:
            raise HttpError(400, LAST_OWNER)
        target.role = payload.role
        target.save(update_fields=["role"])
        record(
            Action.MEMBER_ROLE_CHANGED,
            actor_id=me.user_id,
            business_id=business_id,
            target=f"membership:{target.id}",
            data={"from": old, "to": payload.role},
        )
    return MemberOut(
        id=target.id,
        user_id=target.user_id,
        email=target.user.email,
        full_name=target.user.full_name,
        role=target.role,
        joined_at=target.created_at,
        is_you=target.user_id == me.user_id,
    )


@router.delete("/b/{business_id}/members/{member_id}", response={204: None})
@workspace(Perm.VIEW_WORKSPACE)
def remove_member(request: HttpRequest, business_id: uuid.UUID, member_id: int) -> Status[None]:
    """Owners can remove anyone; everyone can remove themselves (leave)."""
    me = current_membership(request)
    leaving = member_id == me.id
    if not leaving and not allows(me.role, Perm.MANAGE_MEMBERS):
        raise HttpError(403, "Your role in this business does not allow this.")
    owners = _lock_owners()
    target = Membership.objects.select_for_update().filter(id=member_id).first()
    if target is None:
        raise HttpError(404, "Member not found.")
    if target.role == Role.OWNER and owners <= 1:
        raise HttpError(400, LAST_OWNER)
    target.delete()
    record(
        Action.MEMBER_LEFT if leaving else Action.MEMBER_REMOVED,
        actor_id=me.user_id,
        business_id=business_id,
        target=f"membership:{member_id}",
        data={"role": target.role},
    )
    return Status(204, None)


# --- Invitations (owner side) ---------------------------------------------------


def _send_invite(inv: Invitation, inviter: User, business: Business) -> str:
    """Give the invitation a fresh token and expiry, email it, return the link."""
    raw = secrets.token_urlsafe(32)
    inv.token_hash = _hash(raw)
    inv.expires_at = timezone.now() + timedelta(days=settings.INVITATION_TTL_DAYS)
    link = emails.frontend_link("/invite", fragment={"token": raw})
    if inv.pk:
        inv.save(update_fields=["token_hash", "expires_at"])
    else:
        inv.save()
    # Sent after commit so a rolled-back invitation never produces an email.
    context = {
        "inviter_name": inviter.full_name or inviter.email,
        "business_name": business.name,
        "link": link,
        "ttl_days": settings.INVITATION_TTL_DAYS,
    }
    email = inv.email
    transaction.on_commit(lambda: emails.send(email, "invite", context))
    return link


@router.post("/b/{business_id}/invitations", response={201: InvitationCreated})
@workspace(Perm.MANAGE_MEMBERS)
def invite(
    request: HttpRequest, business_id: uuid.UUID, payload: InviteIn
) -> Status[InvitationCreated]:
    me = current_membership(request)
    ratelimit.hit(ratelimit.INVITES_PER_BUSINESS, str(business_id))
    ratelimit.hit(ratelimit.INVITES_PER_USER, str(me.user_id))
    if Membership.objects.filter(user__email=payload.email).exists():
        raise HttpError(400, "That person is already a member of this business.")
    # A new invitation replaces any open one for the same address.
    Invitation.objects.filter(
        Q(email__iexact=payload.email), accepted_at__isnull=True, revoked_at__isnull=True
    ).update(revoked_at=timezone.now())
    inv = Invitation(business_id=business_id, email=payload.email, role=payload.role)
    inv.invited_by_id = me.user_id
    try:
        with transaction.atomic():
            link = _send_invite(inv, me.user, me.business)
    except IntegrityError as exc:  # a simultaneous invite for the same address
        raise HttpError(409, "An invitation for that address was just sent.") from exc
    record(
        Action.INVITATION_CREATED,
        actor_id=me.user_id,
        business_id=business_id,
        target=f"invitation:{inv.id}",
        data={"role": inv.role},
    )
    return Status(201, InvitationCreated(**_invitation_out(inv).dict(), invite_link=link))


@router.post("/b/{business_id}/invitations/{invitation_id}/resend", response=InvitationCreated)
@workspace(Perm.MANAGE_MEMBERS)
def resend_invite(
    request: HttpRequest, business_id: uuid.UUID, invitation_id: int
) -> InvitationCreated:
    me = current_membership(request)
    ratelimit.hit(ratelimit.INVITES_PER_BUSINESS, str(business_id))
    ratelimit.hit(ratelimit.INVITES_PER_USER, str(me.user_id))
    inv = (
        Invitation.objects.select_for_update()
        .filter(id=invitation_id, accepted_at__isnull=True, revoked_at__isnull=True)
        .first()
    )
    if inv is None:
        raise HttpError(404, "Invitation not found.")
    link = _send_invite(inv, me.user, me.business)
    record(
        Action.INVITATION_RESENT,
        actor_id=me.user_id,
        business_id=business_id,
        target=f"invitation:{inv.id}",
    )
    return InvitationCreated(**_invitation_out(inv).dict(), invite_link=link)


@router.delete("/b/{business_id}/invitations/{invitation_id}", response={204: None})
@workspace(Perm.MANAGE_MEMBERS)
def revoke_invite(request: HttpRequest, business_id: uuid.UUID, invitation_id: int) -> Status[None]:
    me = current_membership(request)
    updated = Invitation.objects.filter(
        id=invitation_id, accepted_at__isnull=True, revoked_at__isnull=True
    ).update(revoked_at=timezone.now())
    if not updated:
        raise HttpError(404, "Invitation not found.")
    record(
        Action.INVITATION_REVOKED,
        actor_id=me.user_id,
        business_id=business_id,
        target=f"invitation:{invitation_id}",
    )
    return Status(204, None)


# --- Audit log ------------------------------------------------------------------


@router.get("/b/{business_id}/audit", response=list[AuditEventOut])
@workspace(Perm.VIEW_AUDIT_LOG)
def audit_log(request: HttpRequest, business_id: uuid.UUID) -> list[AuditEventOut]:
    events = list(AuditEvent.objects.filter(business_id=business_id).order_by("-at", "-id")[:200])
    names = dict(
        User.objects.filter(id__in={e.actor_id for e in events if e.actor_id}).values_list(
            "id", "full_name"
        )
    )
    return [
        AuditEventOut(
            id=e.id,
            action=e.action,
            actor_id=e.actor_id,
            actor_name=names.get(e.actor_id, "") if e.actor_id else "",
            target=e.target,
            data=e.data,
            at=e.at,
        )
        for e in events
    ]


# --- Invitations (invitee side) -------------------------------------------------


def _my_open_invitations(user: User) -> list[Invitation]:
    """Open invitations addressed to the user's (verified) email. RLS shows
    only those rows while no business is active."""
    return list(
        Invitation.unscoped.select_related("business")
        .filter(
            email__iexact=user.email,
            accepted_at__isnull=True,
            revoked_at__isnull=True,
            expires_at__gt=timezone.now(),
        )
        .order_by("-created_at")
    )


@router.get("/invitations", response=list[MyInvitationOut])
def my_invitations(request: HttpRequest) -> list[MyInvitationOut]:
    user = _user(request)
    with tenancy.scope(user_id=user.pk, user_email=user.email):
        return [
            MyInvitationOut(
                id=inv.id,
                business_id=inv.business_id,
                business_name=inv.business.name,
                role=inv.role,
                expires_at=inv.expires_at,
            )
            for inv in _my_open_invitations(user)
        ]


def _respond(request: HttpRequest, inv: Invitation | None, *, accept: bool) -> BusinessOut | None:
    """Accept or decline, inside the invitation's business. Called within a
    scope for the user alone, so the lookup could only find invitations
    addressed to their email. The conditional UPDATE makes a link usable once
    even under concurrent clicks."""
    user = _user(request)
    if inv is None or not inv.is_open or inv.email.lower() != user.email.lower():
        raise HttpError(400, INVITE_INVALID)
    with tenancy.scope(business_id=inv.business_id, user_id=user.pk, user_email=user.email):
        claimed = Invitation.objects.filter(
            id=inv.id, accepted_at__isnull=True, revoked_at__isnull=True
        ).update(**{"accepted_at" if accept else "revoked_at": timezone.now()})
        if claimed != 1:
            raise HttpError(400, INVITE_INVALID)
        if not accept:
            record(
                Action.INVITATION_DECLINED,
                actor_id=user.pk,
                business_id=inv.business_id,
                target=f"invitation:{inv.id}",
            )
            return None
        membership, created = Membership.objects.get_or_create(
            business_id=inv.business_id, user=user, defaults={"role": inv.role}
        )
        record(
            Action.INVITATION_ACCEPTED,
            actor_id=user.pk,
            business_id=inv.business_id,
            target=f"invitation:{inv.id}",
            data={"role": membership.role, "already_member": not created},
        )
        business = Business.objects.get(id=inv.business_id)
        security_log.info("invitation.accepted business=%s user=%s", business.id, user.pk)
        return _business_out(business, membership.role)


def _accept(request: HttpRequest, inv: Invitation | None) -> BusinessOut:
    result = _respond(request, inv, accept=True)
    if result is None:  # pragma: no cover - accepting always returns the business
        raise HttpError(400, INVITE_INVALID)
    return result


@router.post("/invitations/accept", response=BusinessOut)
def accept_by_token(request: HttpRequest, payload: AcceptTokenIn) -> BusinessOut:
    user = _user(request)
    ratelimit.hit(ratelimit.VERIFY_PER_IP, ratelimit.client_ip(request))
    with tenancy.scope(user_id=user.pk, user_email=user.email):
        inv = Invitation.unscoped.filter(token_hash=_hash(payload.token)).first()
        return _accept(request, inv)


@router.post("/invitations/{invitation_id}/accept", response=BusinessOut)
def accept_by_id(request: HttpRequest, invitation_id: int) -> BusinessOut:
    user = _user(request)
    with tenancy.scope(user_id=user.pk, user_email=user.email):
        inv = Invitation.unscoped.filter(id=invitation_id).first()
        return _accept(request, inv)


@router.post("/invitations/{invitation_id}/decline", response=MessageOut)
def decline(request: HttpRequest, invitation_id: int) -> MessageOut:
    user = _user(request)
    with tenancy.scope(user_id=user.pk, user_email=user.email):
        inv = Invitation.unscoped.filter(id=invitation_id).first()
        _respond(request, inv, accept=False)
    return MessageOut(detail="Invitation declined.")
