"""Tag rolls and tags: random codes, the roll's life, and voiding."""

import csv
import io

import pytest
from rest_framework.test import APIClient

from apps.accounts.models import AdminProfile, User
from apps.accounts.tests.conftest import access_token, make_rider
from apps.audit.models import AuditLog
from apps.pickups import tags
from apps.pickups.models import Tag

pytestmark = pytest.mark.django_db

ROLLS = "/api/v1/admin/tag-rolls"


@pytest.fixture
def ops():
    user = User.objects.create_user("ops@example.com", "pw", name="Kevin", role="admin")
    AdminProfile.objects.create(user=user, admin_role="ops")
    client = APIClient()
    client.force_authenticate(user, token=access_token(user))
    return client


def generate(ops, size=50):
    return ops.post(ROLLS, {"size": size}, format="json").json()


def test_generate_a_roll_of_unique_random_codes(ops):
    roll = generate(ops, 200)

    assert (roll["status"], roll["size"], roll["unused"]) == ("at_printer", 200, 200)
    assert roll["label"] == f"R{roll['id']:05d}"
    codes = list(Tag.objects.values_list("code", flat=True))
    assert len(set(codes)) == 200
    assert all(len(c) == 10 and set(c) <= set(tags.ALPHABET) for c in codes)
    # No look-alike letters on a sticker.
    assert not set("".join(codes)) & set("ILOU")


def test_collisions_are_drawn_again(ops, monkeypatch):
    """With a code generator that repeats, the roll still fills with unique codes."""
    existing = generate(ops, 1)
    first = Tag.objects.get().code
    draws = iter([first, first, "ABCDEFGHJK", "ABCDEFGHJM"])
    monkeypatch.setattr(tags, "new_code", lambda: next(draws))

    roll = generate(ops, 2)

    assert roll["unused"] == 2
    assert Tag.objects.filter(roll_id=roll["id"]).count() == 2
    assert existing["unused"] == 1


def test_codes_export_for_the_printer(ops):
    roll = generate(ops, 3)

    response = ops.get(f"{ROLLS}/{roll['id']}/codes")

    assert response["Content-Type"] == "text/csv"
    rows = list(csv.reader(io.StringIO(response.content.decode())))
    assert rows[0] == ["roll", "position", "code"]
    assert [r[:2] for r in rows[1:]] == [
        [roll["label"], "1"],
        [roll["label"], "2"],
        [roll["label"], "3"],
    ]


def test_roll_life_receive_issue_return(ops):
    roll = generate(ops)
    otieno = make_rider("otieno@example.com")
    url = f"{ROLLS}/{roll['id']}"

    # Not issuable until it is back from the printer.
    assert ops.post(f"{url}/issue", {"rider": otieno.pk}, format="json").status_code == 409
    assert ops.post(f"{url}/receive").json()["status"] == "in_stock"

    issued = ops.post(f"{url}/issue", {"rider": otieno.pk}, format="json").json()
    assert issued["holder"]["name"] == "Otieno"
    assert [r["id"] for r in ops.get(ROLLS, {"rider": otieno.pk}).json()] == [roll["id"]]

    returned = ops.post(f"{url}/return").json()
    assert (returned["status"], returned["holder"]) == ("in_stock", None)
    actions = set(AuditLog.objects.values_list("action", flat=True))
    assert {"tag_roll.generated", "tag_roll.received", "tag_roll.issued", "tag_roll.returned"} <= (
        actions
    )


def test_void_a_lost_roll_voids_only_unused_tags(ops):
    roll = generate(ops, 3)
    attached = Tag.objects.filter(roll_id=roll["id"]).first()
    attached.status = "attached"
    attached.save()

    voided = ops.post(f"{ROLLS}/{roll['id']}/void", {"reason": "Lost on a matatu"}, format="json")

    assert voided.json()["status"] == "void"
    assert set(Tag.objects.values_list("status", flat=True)) == {"attached", "void"}
    entry = AuditLog.objects.get(action="tag_roll.voided")
    assert entry.after["tags_voided"] == 2
    assert ops.post(f"{ROLLS}/{roll['id']}/void").status_code == 409


def test_look_up_and_void_one_tag_forgiving_typed_codes(ops):
    generate(ops, 1)
    tag = Tag.objects.get()
    typed = tag.code.lower().replace("0", "o").replace("1", "l")

    found = ops.get(f"/api/v1/admin/tags/{typed}").json()
    assert (found["code"], found["status"]) == (tag.code, "unused")

    voided = ops.post(f"/api/v1/admin/tags/{tag.code}/void", {"reason": "Smudged"}, format="json")
    assert voided.json()["status"] == "void"
    assert ops.post(f"/api/v1/admin/tags/{tag.code}/void").json()["error"]["code"] == "tag_state"
    assert ops.get("/api/v1/admin/tags/NOSUCHCODE").status_code == 404


@pytest.mark.parametrize("size", [0, tags.MAX_ROLL_SIZE + 1])
def test_roll_size_is_bounded(ops, size):
    assert ops.post(ROLLS, {"size": size}, format="json").status_code == 400
