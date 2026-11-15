import { useRef, useState } from "react";
import { PermissionsAndroid, Platform } from "react-native";
import {
  RecordingPresets,
  requestRecordingPermissionsAsync,
  setAudioModeAsync,
  useAudioRecorder,
  useAudioRecorderState,
  type RecordingOptions,
} from "expo-audio";
import * as Crypto from "expo-crypto";
import { Directory, File, FileMode, Paths } from "expo-file-system";
import { ChunkCutter, framesPerChunk, framesToSeconds, scanAdtsFrames } from "./adts";
import { addChunk, listChunks } from "./uploadQueue";

// The screens only use this hook. It and adts.ts are the two files to replace if the continuous ADTS recording
// has to give way to a native recorder (ADR-0033).

const CHUNK_SECONDS = 30;
const READ_EVERY_MILLISECONDS = 2000;

const recordingOptions: RecordingOptions = {
  ...RecordingPresets.HIGH_QUALITY,
  extension: ".aac",
  sampleRate: 16000,
  numberOfChannels: 1,
  bitRate: 64000,
  isMeteringEnabled: true,
  android: { extension: ".aac", outputFormat: "aac_adts", audioEncoder: "aac", sampleRate: 16000 },
};

async function sha256Hex(bytes: Uint8Array<ArrayBuffer>): Promise<string> {
  const digest = await Crypto.digest(Crypto.CryptoDigestAlgorithm.SHA256, bytes);

  return Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join("");
}

export function useChunkRecorder(meetingId: string) {
  const recorder = useAudioRecorder(recordingOptions);
  const recorderState = useAudioRecorderState(recorder, 250);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const readTimer = useRef<ReturnType<typeof setInterval> | null>(null);
  const isReading = useRef(false);
  const cutter = useRef<ChunkCutter | null>(null);
  const savesInProgress = useRef<Promise<void>[]>([]);
  const readUpTo = useRef(0);
  const nextSequence = useRef(0);
  const framesCut = useRef(0);
  const sampleRate = useRef(16000);
  const recordingStartedAt = useRef(0);

  const chunkDirectory = new Directory(Paths.document, "recordings", meetingId);

  const saveChunk = (bytes: Uint8Array<ArrayBuffer>, frameCount: number) => {
    const sequence = nextSequence.current++;
    const startedAt = new Date(recordingStartedAt.current + framesToSeconds(framesCut.current, sampleRate.current) * 1000);
    framesCut.current += frameCount;

    const file = new File(chunkDirectory, `chunk_${sequence}.aac`);
    file.create({ overwrite: true });
    file.write(bytes);

    savesInProgress.current.push(
      sha256Hex(bytes).then((sha256) =>
        addChunk({
          meetingId,
          sequence,
          fileUri: file.uri,
          durationSec: framesToSeconds(frameCount, sampleRate.current),
          sizeBytes: bytes.length,
          sha256,
          recordedStartedAt: startedAt.toISOString(),
        }),
      ),
    );
  };

  // The recorder keeps writing one file. Each time we look, we take the new whole frames and cut them into chunks.
  const readNewBytes = () => {
    if (!recorder.uri) return;

    const handle = new File(recorder.uri).open(FileMode.ReadOnly);

    try {
      const available = (handle.size ?? 0) - readUpTo.current;

      if (available <= 0) return;

      handle.offset = readUpTo.current;
      const scan = scanAdtsFrames(handle.readBytes(available));

      readUpTo.current += scan.bytesUsed;

      if (scan.sampleRate) sampleRate.current = scan.sampleRate;

      if (!cutter.current) cutter.current = new ChunkCutter(framesPerChunk(CHUNK_SECONDS, sampleRate.current), saveChunk);

      for (const frame of scan.frames) cutter.current.addFrame(frame);
    } finally {
      handle.close();
    }
  };

  const readSafely = () => {
    if (isReading.current) return;

    isReading.current = true;

    try {
      readNewBytes();
    } catch {
      setErrorMessage("A part of the recording could not be saved.");
    } finally {
      isReading.current = false;
    }
  };

  const start = async (): Promise<boolean> => {
    setErrorMessage(null);

    const microphone = await requestRecordingPermissionsAsync();

    if (!microphone.granted) {
      setErrorMessage("The microphone is switched off for this app. Allow it in Settings, then try again.");
      return false;
    }

    // Background recording runs as a foreground service, and Android will not start one without this permission.
    if (Platform.OS === "android" && Platform.Version >= 33) {
      await PermissionsAndroid.request(PermissionsAndroid.PERMISSIONS.POST_NOTIFICATIONS);
    }

    if (!chunkDirectory.exists) chunkDirectory.create({ intermediates: true });

    // After a crash the earlier chunks are still in the queue, so numbering carries on after them.
    nextSequence.current = (await listChunks(meetingId)).length;
    cutter.current = null;
    readUpTo.current = 0;
    framesCut.current = 0;
    savesInProgress.current = [];

    try {
      await setAudioModeAsync({
        allowsRecording: true,
        playsInSilentMode: true,
        allowsBackgroundRecording: true,
        interruptionMode: "mixWithOthers",
      });
      await recorder.prepareToRecordAsync();
      recorder.record();
    } catch {
      setErrorMessage("The microphone could not start. Close other apps that use it, then try again.");
      return false;
    }

    recordingStartedAt.current = Date.now();
    readTimer.current = setInterval(readSafely, READ_EVERY_MILLISECONDS);

    return true;
  };

  const stop = async () => {
    if (readTimer.current) clearInterval(readTimer.current);

    readTimer.current = null;

    try {
      await recorder.stop();
      await setAudioModeAsync({ allowsRecording: false });
    } catch {
      setErrorMessage("The recording did not stop cleanly. What was recorded so far is kept.");
    }

    readSafely();
    cutter.current?.finish();
    await Promise.all(savesInProgress.current);
  };

  return {
    isRecording: recorderState.isRecording,
    durationMillis: recorderState.durationMillis,
    metering: recorderState.metering,
    errorMessage,
    start,
    stop,
  };
}
