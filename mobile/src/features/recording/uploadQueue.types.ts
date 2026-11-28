// Shared by uploadQueue.native.ts (the real queue) and uploadQueue.web.ts (a stand-in), so both keep the same shape.

export type QueuedChunk = {
  meetingId: string;
  sequence: number;
  fileUri: string;
  durationSec: number;
  sizeBytes: number;
  sha256: string;
  recordedStartedAt: string | null;
  isUploaded: boolean;
};

export type UploadQueue = {
  addChunk: (chunk: Omit<QueuedChunk, "isUploaded">) => Promise<void>;
  listChunks: (meetingId: string) => Promise<QueuedChunk[]>;
  markUploaded: (meetingId: string, sequence: number) => Promise<void>;
  markPending: (meetingId: string, sequences: number[]) => Promise<void>;
};
