"""Groups, their members and feeds, always run as one person (see postgres.py)."""

from __future__ import annotations

from psycopg import errors as pg

from app.domain.accounts import FeedItem, Group, GroupRef, GroupSummary, Person
from app.domain.errors import BadInput

FEED = (
    "select * from ("
    " select 'paper' as kind, pg.shared_at as at, u.display_name as actor, p.id as paper_id, p.title,"
    "        null::text as excerpt"
    " from paper_groups pg join papers p on p.id = pg.paper_id left join users u on u.id = pg.shared_by"
    " where pg.group_id = %(g)s"
    " union all"
    " select 'note', n.created_at, u.display_name, p.id, p.title, left(n.body, 240)"
    " from notes n join papers p on p.id = n.paper_id"
    " join paper_groups pg on pg.paper_id = p.id and pg.group_id = %(g)s"
    " left join users u on u.id = n.author_id"
    " where n.visibility = 'shared'"
    ") f order by at desc limit %(k)s"
)


class GroupsMixin:
    def my_groups(self, uid: int) -> list[GroupSummary]:
        with self._as(uid) as c:
            rows = c.execute(
                "select g.id, g.name, g.owner_id, g.created_at, "
                "(select count(*) from group_members m where m.group_id = g.id)::int as members, "
                "(select count(*) from paper_groups pg where pg.group_id = g.id)::int as papers "
                "from groups g order by lower(g.name), g.id"
            ).fetchall()
        return [GroupSummary(**r) for r in rows]

    def my_group_ids(self, uid: int) -> set[int]:
        with self._as(uid) as c:
            return {r["group_id"] for r in c.execute(
                "select group_id from group_members where user_id = %s", (uid,))}

    def create_group(self, uid: int, name: str) -> int:
        with self._as(uid) as c:
            gid = c.execute("insert into groups(name, owner_id) values (%s, %s) returning id",
                            (name, uid)).fetchone()["id"]
            c.execute("insert into group_members(group_id, user_id) values (%s, %s)", (gid, uid))
            return gid

    def get_group(self, uid: int, group_id: int) -> Group | None:
        with self._as(uid) as c:
            g = c.execute("select id, name, owner_id, created_at from groups where id = %s", (group_id,)).fetchone()
            if g is None:
                return None
            members = c.execute(
                "select u.id, u.username, u.display_name from group_members m join users u on u.id = m.user_id "
                "where m.group_id = %s order by lower(u.display_name)", (group_id,),
            ).fetchall()
            feed = c.execute(FEED, {"g": group_id, "k": 50}).fetchall()
        return Group(**g, members=[Person(**m) for m in members], feed=[FeedItem(**f) for f in feed])

    def rename_group(self, uid: int, group_id: int, name: str) -> bool:
        with self._as(uid) as c:
            return c.execute("update groups set name = %s where id = %s", (name, group_id)).rowcount > 0

    def delete_group(self, uid: int, group_id: int) -> bool:
        with self._as(uid) as c:
            return c.execute("delete from groups where id = %s", (group_id,)).rowcount > 0

    def add_member(self, uid: int, group_id: int, member_id: int) -> None:
        try:
            with self._as(uid) as c:
                c.execute("insert into group_members(group_id, user_id) values (%s, %s)", (group_id, member_id))
        except pg.UniqueViolation as e:
            raise BadInput("already in this group") from e

    def remove_member(self, uid: int, group_id: int, member_id: int) -> bool:
        with self._as(uid) as c:
            return c.execute("delete from group_members where group_id = %s and user_id = %s",
                             (group_id, member_id)).rowcount > 0

    def feed(self, uid: int, group_id: int, limit: int) -> list[FeedItem]:
        with self._as(uid) as c:
            return [FeedItem(**f) for f in c.execute(FEED, {"g": group_id, "k": limit})]

    def group_refs(self, uid: int, paper_id: int) -> list[GroupRef]:
        with self._as(uid) as c:
            return [GroupRef(**g) for g in c.execute(
                "select g.id, g.name from paper_groups pg join groups g on g.id = pg.group_id "
                "where pg.paper_id = %s order by g.name", (paper_id,))]
