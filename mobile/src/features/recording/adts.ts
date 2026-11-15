// An ADTS file is a plain list of AAC frames, each starting with a 7 byte header. Because every frame says how long
// it is, we can walk a recording while it is still being written and cut it between frames. See ADR-0033.

const HEADER_BYTES = 7;
const SAMPLES_PER_FRAME = 1024;
const SAMPLE_RATES = [96000, 88200, 64000, 48000, 44100, 32000, 24000, 22050, 16000, 12000, 11025, 8000, 7350];

export type AdtsScan = {
  frames: Uint8Array[];
  bytesUsed: number;
  sampleRate: number | null;
  channels: number | null;
  lostSyncAt: number | null;
};

// Only whole frames are returned. A frame that is still being written stays unread (bytesUsed stops before it),
// so the next scan starts on a frame boundary.
export function scanAdtsFrames(bytes: Uint8Array): AdtsScan {
  const frames: Uint8Array[] = [];
  let position = 0;
  let sampleRate: number | null = null;
  let channels: number | null = null;

  while (position + HEADER_BYTES <= bytes.length) {
    const startsWithSync = bytes[position] === 0xff && (bytes[position + 1] & 0xf0) === 0xf0;
    const frameLength = ((bytes[position + 3] & 0x03) << 11) | (bytes[position + 4] << 3) | (bytes[position + 5] >> 5);

    if (!startsWithSync || frameLength < HEADER_BYTES) {
      return { frames, bytesUsed: position, sampleRate, channels, lostSyncAt: position };
    }

    if (position + frameLength > bytes.length) break;

    sampleRate = SAMPLE_RATES[(bytes[position + 2] >> 2) & 0x0f] ?? null;
    channels = ((bytes[position + 2] & 0x01) << 2) | (bytes[position + 3] >> 6);
    frames.push(bytes.subarray(position, position + frameLength));
    position += frameLength;
  }

  return { frames, bytesUsed: position, sampleRate, channels, lostSyncAt: null };
}

export function framesToSeconds(frameCount: number, sampleRate: number): number {
  return (frameCount * SAMPLES_PER_FRAME) / sampleRate;
}

export function framesPerChunk(chunkSeconds: number, sampleRate: number): number {
  return Math.round((chunkSeconds * sampleRate) / SAMPLES_PER_FRAME);
}

export function joinBytes(pieces: Uint8Array[]): Uint8Array<ArrayBuffer> {
  const total = pieces.reduce((sum, piece) => sum + piece.length, 0);
  const joined = new Uint8Array(total);
  let position = 0;

  for (const piece of pieces) {
    joined.set(piece, position);
    position += piece.length;
  }

  return joined;
}

// Collects frames until a chunk is full, then hands the chunk over. The last chunk of a recording is usually
// shorter, so finish() hands over whatever is left.
export class ChunkCutter {
  private pieces: Uint8Array[] = [];

  constructor(
    private framesInFullChunk: number,
    private onChunk: (bytes: Uint8Array<ArrayBuffer>, frameCount: number) => void,
  ) {}

  addFrame(frame: Uint8Array) {
    this.pieces.push(frame);

    if (this.pieces.length === this.framesInFullChunk) this.finish();
  }

  finish() {
    if (this.pieces.length === 0) return;

    const frameCount = this.pieces.length;
    const bytes = joinBytes(this.pieces);
    this.pieces = [];
    this.onChunk(bytes, frameCount);
  }
}
