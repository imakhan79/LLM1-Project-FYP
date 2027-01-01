"""Store and retrieve meeting records. Row Level Security limits every query."""

from __future__ import annotations

from typing import Any, Mapping, Sequence

import httpx
from supabase import Client, PostgrestAPIError

from ai.schemas import UNSPECIFIED, MeetingSummary
from ai.verifier import VerificationReport
from database.local_store import Approval, SharingLog
from database.supabase_client import DatabaseError
from dictionary.matcher import KeywordMatch
from speech.timestamps import Segment

Row = dict[str, Any]


def _stated(value: str) -> str | None:
    """Convert the 'unspecified' marker to a database null."""
    return None if value.strip().casefold() in {"", UNSPECIFIED} else value.strip()


class MeetingRepository:
    """Create, read, update and delete the signed-in user's meetings."""

    def __init__(self, client: Client) -> None:
        self._client = client

    def create(self, title: str, duration_seconds: float = 0) -> Row:
        """Create a meeting."""
        row = {"title": title.strip(), "duration_seconds": round(duration_seconds, 2)}
        return self._insert("meetings", [row])[0]

    def history(self, limit: int = 50) -> list[Row]:
        """Return the most recent meetings first."""
        query = self._client.table("meetings").select("*")
        return self._run(query.order("meeting_date", desc=True).limit(limit))

    def update(self, meeting_id: str, **changes: Any) -> Row:
        """Change the title, notes, date, duration or status."""
        allowed = {"title", "notes", "meeting_date", "duration_seconds", "status"}
        if not changes or not changes.keys() <= allowed:
            raise ValueError(f"Changes must be one or more of {sorted(allowed)}.")
        rows = self._run(self._client.table("meetings").update(changes).eq("id", meeting_id))
        if not rows:
            raise DatabaseError("Meeting not found.")
        return rows[0]

    def delete(self, meeting_id: str, confirmed: bool) -> None:
        """Permanently delete a meeting and everything linked to it."""
        if not confirmed:
            raise ValueError("Deletion must be confirmed by the user.")
        if not self._run(self._client.table("meetings").delete().eq("id", meeting_id)):
            raise DatabaseError("Meeting not found.")

    def save_result(
        self,
        title: str,
        segments: Sequence[Segment],
        matches: Sequence[KeywordMatch],
        minutes: MeetingSummary,
        report: VerificationReport,
        provider: str,
        model: str,
        participants: Sequence[str] = (),
        original_texts: Mapping[int, str] | None = None,
        approval: Approval | None = None,
        approval_valid: bool = False,
        sharing_logs: Sequence[SharingLog] = (),
    ) -> str:
        """Save one processed meeting and return its id.

        The REST API has no multi-request transaction, so a failure part way
        through deletes the new meeting, which cascades to its children.
        """
        meeting_id = self.create(title, max((s.end for s in segments), default=0))["id"]
        try:
            self._insert("participants", [
                {"meeting_id": meeting_id, "name": name} for name in participants
            ])
            summary_id = self._save_children(
                meeting_id, segments, matches, minutes, report, provider, model,
                original_texts or {},
            )
            if approval:
                self._save_approval(
                    meeting_id, summary_id, approval, approval_valid, sharing_logs)
            approved = approval is not None and approval_valid
            self.update(meeting_id, status="approved" if approved else "summarized")
        except Exception:
            try:
                self.delete(meeting_id, confirmed=True)
            except DatabaseError as error:
                raise DatabaseError(
                    f"Saving failed and incomplete meeting {meeting_id} remains."
                ) from error
            raise
        return meeting_id

    def _save_children(
        self, meeting_id: str, segments: Sequence[Segment], matches: Sequence[KeywordMatch],
        minutes: MeetingSummary, report: VerificationReport, provider: str, model: str,
        originals: Mapping[int, str],
    ) -> str:
        rows = self._insert("transcript_segments", [
            {"meeting_id": meeting_id, "segment_number": s.id, "start_seconds": s.start,
             "end_seconds": s.end, "original_text": originals.get(s.id, s.text),
             "corrected_text": s.text if s.id in originals else None}
            for s in segments
        ])
        segment_ids = {row["segment_number"]: row["id"] for row in rows}
        self._insert("keyword_matches", [
            {"meeting_id": meeting_id, "segment_id": segment_ids[m.segment_id],
             "canonical": m.canonical, "matched_text": m.matched_text,
             "match_type": m.match_type, "confidence": m.confidence}
            for m in matches
        ])
        parent = {
            "meeting_id": meeting_id,
            "summary_id": self._insert("summaries", [{
                "meeting_id": meeting_id, "provider": provider, "model": model,
                "executive_summary": minutes.summary, "content": minutes.model_dump(),
            }])[0]["id"],
        }
        # PostgREST returns inserted rows in request order.
        decisions = self._insert("decisions", [
            {**parent, "text": decision.text} for decision in minutes.decisions
        ])
        actions = self._insert("action_items", [
            {**parent, "task": action.task, "owner": _stated(action.owner),
             "deadline": _stated(action.deadline)}
            for action in minutes.actions
        ])
        linked = {
            "decision": ("decision_id", iter(decisions)),
            "action": ("action_item_id", iter(actions)),
        }
        evidence = []
        for claim in report.claims:
            links = {"decision_id": None, "action_item_id": None}
            if claim.claim_type in linked:
                column, saved_rows = linked[claim.claim_type]
                links[column] = next(saved_rows)["id"]
            evidence += [
                {**parent, **links, "segment_id": segment_ids[number],
                 "claim_type": claim.claim_type, "claim_text": claim.text,
                 "reference_valid": claim.reference_valid,
                 "human_status": claim.human_status}
                for number in dict.fromkeys(claim.evidence) if number in segment_ids
            ]
        self._insert("evidence", evidence)
        return parent["summary_id"]

    def _save_approval(
        self, meeting_id: str, summary_id: str, approval: Approval, valid: bool,
        sharing_logs: Sequence[SharingLog],
    ) -> None:
        """Save the latest approval and the messages prepared under it."""
        approval_id = self._insert("approvals", [{
            "meeting_id": meeting_id, "summary_id": summary_id,
            "document_hash": approval.document_hash,
            "recipients_hash": approval.recipients_hash,
            "status": "approved" if valid else "invalidated",
            "approved_at": approval.approved_at.isoformat(),
        }])[0]["id"]
        self._insert("sharing_logs", [
            {"meeting_id": meeting_id, "approval_id": approval_id, "channel": log.channel,
             "recipient": log.recipient, "status": "prepared",
             "created_at": log.created_at.isoformat()}
            for log in sharing_logs if log.created_at >= approval.approved_at
        ])

    def _insert(self, table: str, rows: list[Row]) -> list[Row]:
        return self._run(self._client.table(table).insert(rows)) if rows else []

    @staticmethod
    def _run(query: Any) -> list[Row]:
        try:
            return query.execute().data
        except PostgrestAPIError as error:
            raise DatabaseError(f"Database error: {error.message}") from error
        except httpx.HTTPError as error:
            raise DatabaseError("Cannot reach Supabase. Check the internet.") from error
