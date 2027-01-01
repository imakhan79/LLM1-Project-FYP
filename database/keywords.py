"""Synchronize the keyword dictionary with Supabase."""

from __future__ import annotations

from typing import Any, Sequence

import httpx
from supabase import Client, PostgrestAPIError

from database.supabase_client import DatabaseError
from dictionary.matcher import Keyword


class KeywordRepository:
    """Upload or download the signed-in user's dictionary."""

    def __init__(self, client: Client) -> None:
        self._client = client

    def download(self) -> list[Keyword]:
        """Return the cloud dictionary."""
        rows = self._run(
            self._client.table("keywords")
            .select("keyword,canonical,category,keyword_aliases(alias)").order("keyword")
        )
        return [
            Keyword(r["keyword"], r["canonical"],
                    tuple(dict.fromkeys(
                        [r["keyword"], *sorted(a["alias"] for a in r["keyword_aliases"])])),
                    r["category"])
            for r in rows
        ]

    def upload(self, keywords: Sequence[Keyword]) -> None:
        """Make the cloud dictionary match this one.

        Additions come first and removals last, so an interrupted upload can leave
        extra entries but does not lose any. Running it again completes it.
        """
        if not keywords:
            raise DatabaseError("The dictionary is empty.")
        saved = self._run(self._client.table("keywords").upsert(
            [{"keyword": k.key, "canonical": k.canonical, "category": k.category}
             for k in keywords], on_conflict="user_id,keyword"))
        ids = {row["keyword"]: row["id"] for row in saved}
        wanted = {(ids[k.key], alias) for k in keywords for alias in k.aliases}
        self._run(self._client.table("keyword_aliases").upsert(
            [{"keyword_id": i, "alias": alias} for i, alias in sorted(wanted)],
            on_conflict="keyword_id,alias"))
        for table, stale in (
            ("keyword_aliases", [
                r["id"] for r in self._run(
                    self._client.table("keyword_aliases").select("id,keyword_id,alias"))
                if r["keyword_id"] in ids.values() and (r["keyword_id"], r["alias"]) not in wanted
            ]),
            ("keywords", [
                r["id"] for r in self._run(self._client.table("keywords").select("id"))
                if r["id"] not in ids.values()
            ]),
        ):
            for start in range(0, len(stale), 50):
                self._run(self._client.table(table).delete().in_("id", stale[start:start + 50]))

    @staticmethod
    def _run(query: Any) -> list[dict[str, Any]]:
        try:
            return query.execute().data
        except PostgrestAPIError as error:
            raise DatabaseError(f"Database error: {error.message}") from error
        except httpx.HTTPError as error:
            raise DatabaseError("Cannot reach Supabase. Check the internet.") from error
