"""Use cases for groups: make one, add lab members, see what was posted to it."""

from __future__ import annotations

from app.domain import accounts as A
from app.domain.errors import BadInput, Forbidden, NotFound
from app.ports import GroupRepository

FEED_SIZE = 50


class GroupService:
    def __init__(self, repo: GroupRepository) -> None:
        self.repo = repo

    def mine(self, uid: int) -> list[A.GroupSummary]:
        return self.repo.my_groups(uid)

    def create(self, uid: int, name: str) -> A.Group:
        gid = self.repo.create_group(uid, A.clean_group_name(name))
        return self.get(uid, gid)

    def get(self, uid: int, group_id: int) -> A.Group:
        g = self.repo.get_group(uid, group_id)
        if g is None:  # also when it exists but uid is not in it: no hint that it exists
            raise NotFound("group not found")
        return g

    def _owned(self, uid: int, group_id: int) -> A.Group:
        g = self.get(uid, group_id)
        if g.owner_id != uid:
            raise Forbidden("only the group's owner can do this")
        return g

    def rename(self, uid: int, group_id: int, name: str) -> A.Group:
        self._owned(uid, group_id)
        self.repo.rename_group(uid, group_id, A.clean_group_name(name))
        return self.get(uid, group_id)

    def delete(self, uid: int, group_id: int) -> None:
        self._owned(uid, group_id)
        self.repo.delete_group(uid, group_id)

    def add_member(self, uid: int, group_id: int, member: A.Person) -> A.Group:
        g = self._owned(uid, group_id)
        if any(m.id == member.id for m in g.members):
            raise BadInput(f"{member.username} is already in this group")
        self.repo.add_member(uid, group_id, member.id)
        return self.get(uid, group_id)

    def remove_member(self, uid: int, group_id: int, member_id: int) -> None:
        """The owner removes anyone else; a member removes only themselves (leaves)."""
        g = self.get(uid, group_id)
        if member_id == g.owner_id:
            raise BadInput("the owner cannot leave; delete the group instead")
        if uid != g.owner_id and uid != member_id:
            raise Forbidden("only the group's owner can remove others")
        if not self.repo.remove_member(uid, group_id, member_id):
            raise NotFound("not a member of this group")

    def check_postable(self, uid: int, group_ids: list[int]) -> None:
        """A paper can be posted only to groups its owner is in."""
        outside = set(group_ids) - self.repo.my_group_ids(uid)
        if outside:
            raise Forbidden("you can post only to groups you are in")
