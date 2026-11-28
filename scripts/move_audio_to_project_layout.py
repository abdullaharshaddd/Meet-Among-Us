"""One-off: copies recordings saved under the old key layout to the project layout and updates the rows.

  old chunk:  meetings/{meeting_id}/{user_id}/chunk_{n}.aac
  new chunk:  workspaces/{workspace_id}/projects/{project_id}/meetings/{meeting_id}/raw/{user_id}/chunk_{n:05d}.aac
  old audio:  meetings/{meeting_id}/{uuid}.{fmt}      (meeting_audio, the single-file upload)
  new audio:  workspaces/.../meetings/{meeting_id}/legacy/{uuid}.{fmt}

Dry run by default: it prints every move and changes nothing. With --confirm it copies each object (the old one
stays in place), checks the copy exists, then points the row at the new key. Old objects are only deleted with
the extra flag --delete-old, which you would run after checking the new keys work.

Run with:
    cd backend && uv run python ../scripts/move_audio_to_project_layout.py                  (dry run, lists moves)
    cd backend && uv run python ../scripts/move_audio_to_project_layout.py --confirm
    cd backend && uv run python ../scripts/move_audio_to_project_layout.py --confirm --delete-old
"""

import argparse
import sys

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import storage, storage_keys
from app.core.db import engine
from app.models.meeting import Meeting, MeetingAudio
from app.models.recording import AudioChunk, RecordingTrack

NEW_LAYOUT = "workspaces/"


def planned_moves(db: Session) -> list[tuple[object, str, str]]:
    """(row, old key, new key) for every row still on the old layout."""
    moves = []
    chunks = db.execute(
        select(AudioChunk, RecordingTrack, Meeting)
        .join(RecordingTrack, RecordingTrack.id == AudioChunk.track_id)
        .join(Meeting, Meeting.id == RecordingTrack.meeting_id)
    ).all()

    for chunk, track, meeting in chunks:
        if chunk.audio_key.startswith(NEW_LAYOUT) or track.user_id is None:
            continue

        new_key = storage_keys.chunk_key(meeting.workspace_id, meeting.project_id, meeting.id, track.user_id, chunk.sequence)
        moves.append((chunk, chunk.audio_key, new_key))

    audios = db.execute(select(MeetingAudio, Meeting).join(Meeting, Meeting.id == MeetingAudio.meeting_id)).all()

    for audio, meeting in audios:
        if audio.audio_key.startswith(NEW_LAYOUT):
            continue

        name = audio.audio_key.rsplit("/", 1)[-1]
        new_key = f"{storage_keys.meeting_prefix(meeting.workspace_id, meeting.project_id, meeting.id)}legacy/{name}"
        moves.append((audio, audio.audio_key, new_key))

    return moves


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--confirm", action="store_true", help="really copy and update rows")
    parser.add_argument("--delete-old", action="store_true", help="after copying, delete the old objects")
    args = parser.parse_args()

    if args.delete_old and not args.confirm:
        print("--delete-old only makes sense together with --confirm.")
        return 2

    with Session(engine) as db:
        moves = planned_moves(db)

        for _, old_key, new_key in moves:
            print(f"{old_key}\n  -> {new_key}")

        print(f"\n{len(moves)} object(s) to move.")

        if not args.confirm:
            print("Dry run: nothing was changed. Check the list, then run again with --confirm.")
            return 0

        for row, old_key, new_key in moves:
            storage.copy_object(old_key, new_key)

            if storage.object_size(new_key) is None:
                print(f"Copy not found at {new_key}; stopping. Rows moved so far keep working.")
                db.commit()
                return 1

            row.audio_key = new_key
            db.commit()

            if args.delete_old:
                storage.delete_objects([old_key])

        print("Done.")

    return 0


if __name__ == "__main__":
    sys.exit(main())
