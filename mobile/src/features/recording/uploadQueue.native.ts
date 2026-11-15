import * as SQLite from "expo-sqlite";
import type { QueuedChunk, UploadQueue } from "./uploadQueue.types";

export type { QueuedChunk } from "./uploadQueue.types";

// Every chunk the phone has cut, kept in a small database so the list survives the app being closed.
// A chunk stays here until the server confirms the whole recording (ADR-0032).

type ChunkRow = {
  meeting_id: string;
  sequence: number;
  file_uri: string;
  duration_sec: number;
  size_bytes: number;
  sha256: string;
  recorded_started_at: string | null;
  is_uploaded: number;
};

let databasePromise: Promise<SQLite.SQLiteDatabase> | null = null;

function getDatabase() {
  if (!databasePromise) {
    databasePromise = SQLite.openDatabaseAsync("recording.db").then(async (database) => {
      await database.execAsync(`
        CREATE TABLE IF NOT EXISTS chunks (
          meeting_id TEXT NOT NULL,
          sequence INTEGER NOT NULL,
          file_uri TEXT NOT NULL,
          duration_sec REAL NOT NULL,
          size_bytes INTEGER NOT NULL,
          sha256 TEXT NOT NULL,
          recorded_started_at TEXT,
          is_uploaded INTEGER NOT NULL DEFAULT 0,
          PRIMARY KEY (meeting_id, sequence)
        );
      `);

      return database;
    });
  }

  return databasePromise;
}

function toChunk(row: ChunkRow): QueuedChunk {
  return {
    meetingId: row.meeting_id,
    sequence: row.sequence,
    fileUri: row.file_uri,
    durationSec: row.duration_sec,
    sizeBytes: row.size_bytes,
    sha256: row.sha256,
    recordedStartedAt: row.recorded_started_at,
    isUploaded: row.is_uploaded === 1,
  };
}

export const addChunk: UploadQueue["addChunk"] = async (chunk) => {
  const database = await getDatabase();

  await database.runAsync(
    `INSERT OR REPLACE INTO chunks
       (meeting_id, sequence, file_uri, duration_sec, size_bytes, sha256, recorded_started_at, is_uploaded)
     VALUES (?, ?, ?, ?, ?, ?, ?, 0)`,
    chunk.meetingId,
    chunk.sequence,
    chunk.fileUri,
    chunk.durationSec,
    chunk.sizeBytes,
    chunk.sha256,
    chunk.recordedStartedAt,
  );
}

export const listChunks: UploadQueue["listChunks"] = async (meetingId) => {
  const database = await getDatabase();
  const rows = await database.getAllAsync<ChunkRow>("SELECT * FROM chunks WHERE meeting_id = ? ORDER BY sequence", meetingId);

  return rows.map(toChunk);
}

export const markUploaded: UploadQueue["markUploaded"] = async (meetingId, sequence) => {
  const database = await getDatabase();

  await database.runAsync("UPDATE chunks SET is_uploaded = 1 WHERE meeting_id = ? AND sequence = ?", meetingId, sequence);
}

// The server said it is missing these, so they have to go up again.
export const markPending: UploadQueue["markPending"] = async (meetingId, sequences) => {
  const database = await getDatabase();

  for (const sequence of sequences) {
    await database.runAsync("UPDATE chunks SET is_uploaded = 0 WHERE meeting_id = ? AND sequence = ?", meetingId, sequence);
  }
}
