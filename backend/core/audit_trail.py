"""Snapshots for reconstructing access changes after a role or account changes."""

ACCESS_PREFIXES = ("role.", "assignment.", "membership.", "invitation.", "access.")


def person_snapshot(user):
    return {"id": user.pk, "label": user.display_name or user.username}


def role_snapshot(role):
    if role is None:
        return None
    return {
        "id": str(role.pk),
        "label": role.name,
        "collection_id": str(role.collection_id) if role.collection_id else None,
        "collection": role.collection.title if role.collection_id else None,
        "permissions": sorted(set(role.permissions)),
    }


def membership_snapshot(membership):
    return {
        "clearance": membership.clearance,
        "external": membership.external,
        "active": membership.active,
        "expires_at": membership.expires_at.isoformat() if membership.expires_at else None,
    }


def changes(before, after):
    return {
        key: {"before": before.get(key), "after": value}
        for key, value in after.items() if before.get(key) != value
    }


def assignment_detail(assignment):
    return {
        "member": str(assignment.member_id),
        "target": person_snapshot(assignment.member.user),
        "role": role_snapshot(assignment.role),
    }


def invitation_detail(invitation):
    return {
        "target": {"label": invitation.email},
        "role": role_snapshot(invitation.role),
        "expires_at": invitation.expires_at.isoformat(),
    }
