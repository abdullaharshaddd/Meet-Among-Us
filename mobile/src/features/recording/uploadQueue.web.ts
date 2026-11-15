import type { QueuedChunk, UploadQueue } from "./uploadQueue.types";

export type { QueuedChunk } from "./uploadQueue.types";

// Recording only works in the mobile app. This stand-in keeps the web bundle free of expo-sqlite, whose web
// build needs a wasm file and special browser headers. It remembers chunks in memory only, and nothing
// on web ever adds one.
const chunks: QueuedChunk[] = [];

const queue: UploadQueue = {
  addChunk: async (chunk) => {
    chunks.push({ ...chunk, isUploaded: false });
  },
  listChunks: async (meetingId) => chunks.filter((chunk) => chunk.meetingId === meetingId),
  markUploaded: async (meetingId, sequence) => {
    for (const chunk of chunks) if (chunk.meetingId === meetingId && chunk.sequence === sequence) chunk.isUploaded = true;
  },
  markPending: async (meetingId, sequences) => {
    for (const chunk of chunks) if (chunk.meetingId === meetingId && sequences.includes(chunk.sequence)) chunk.isUploaded = false;
  },
};

export const { addChunk, listChunks, markUploaded, markPending } = queue;
