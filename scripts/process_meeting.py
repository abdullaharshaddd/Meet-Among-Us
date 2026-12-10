"""Dev tool: start processing for a meeting whose recordings have all been uploaded, and watch it finish.

It calls POST /meetings/{id}/process, then polls GET /meetings/{id}/status. Use it for meetings that were
recorded before processing started by itself, and it also works as a retry for a meeting that failed.

You can give the meeting's id or its exact title. The access token is minted locally for the meeting's host, so
this only works against a backend that shares this machine's .env. It is not a login flow.

Add --redo to process a meeting that is already done from scratch: alignment, transcript (with Roman Urdu) and
summary are all made again, so a change to the pipeline shows up on an old meeting. The old results are replaced.

Run with (backend and ML service already running):
    cd backend && uv run python ../scripts/process_meeting.py Mastii
    cd backend && uv run python ../scripts/process_meeting.py Test --redo
"""

import argparse
import sys
import time
from uuid import UUID

import requests
from sqlalchemy import select

from app.core.config import settings
from app.core.db import SessionLocal
from app.core.security import create_access_token
from app.models.meeting import FailedStep, Meeting, MeetingStatus
from app.models.recording import RecordingTrack

POLL_EVERY_SECONDS = 3
GIVE_UP_AFTER_SECONDS = 30 * 60


def find_meeting(name_or_id: str) -> Meeting:
    with SessionLocal() as db:
        try:
            meeting = db.get(Meeting, UUID(name_or_id))
        except ValueError:
            meeting = db.scalars(select(Meeting).where(Meeting.title == name_or_id).order_by(Meeting.created_at.desc())).first()

        if meeting is None or meeting.host_user_id is None:
            sys.exit(f"No meeting with a host found for '{name_or_id}'.")

        return meeting


def reset_for_redo(meeting_id: UUID) -> None:
    """Puts a finished meeting back to "failed at align", which is the state the normal retry starts from."""
    with SessionLocal() as db:
        meeting = db.get(Meeting, meeting_id)
        meeting.status = MeetingStatus.FAILED
        meeting.failed_step = FailedStep.ALIGN
        meeting.failure_reason = "Reprocessing from scratch."
        meeting.transcribed_at = None
        meeting.summarized_at = None

        for track in db.scalars(select(RecordingTrack).where(RecordingTrack.meeting_id == meeting_id)):
            track.is_reference = False
            track.chirp_start_offset_ms = None
            track.chirp_end_offset_ms = None
            track.global_offset_ms = None
            track.clock_drift_ppm = None

        db.commit()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("meeting", help="the meeting id, or its exact title (the newest one wins)")
    parser.add_argument("--redo", action="store_true", help="process a finished meeting again from the start")
    arguments = parser.parse_args()

    meeting = find_meeting(arguments.meeting)
    headers = {"Authorization": f"Bearer {create_access_token(meeting.host_user_id)}"}
    base_url = f"{settings.api_base_url}/meetings/{meeting.id}"

    print(f"Meeting '{meeting.title}' is {meeting.status.value}.")

    if arguments.redo:
        reset_for_redo(meeting.id)
        print("Reset to the start. The old alignment, transcript and summary will be replaced.")

    started = requests.post(f"{base_url}/process", headers=headers)

    if not started.ok:
        sys.exit(f"Starting processing failed: {started.status_code} {started.text}")

    print("Processing started. Waiting for the result...")
    began = time.time()
    last_line = ""

    while time.time() - began < GIVE_UP_AFTER_SECONDS:
        current = requests.get(f"{base_url}/status", headers=headers).json()
        line = f"status={current['status']} step={current['current_step']} transcript={current['transcript_ready']} summary={current['summary_ready']}"

        if line != last_line:
            print(f"  [{time.time() - began:5.0f}s] {line}")
            last_line = line

        if current["status"] == "done":
            alignment = requests.get(f"{base_url}/alignment", headers=headers).json()

            for track in alignment["tracks"]:
                print(f"  track {track['name']}: reference={track['is_reference']} offset_ms={track['offset_ms']} drift_ppm={track['drift_ppm']}")

            print("Done.")

            return

        if current["status"] == "failed":
            sys.exit(f"Failed at the {current['failed_step']} step: {current['failure_reason']}")

        time.sleep(POLL_EVERY_SECONDS)

    sys.exit("Still processing after 30 minutes. Check the backend log.")


if __name__ == "__main__":
    main()
