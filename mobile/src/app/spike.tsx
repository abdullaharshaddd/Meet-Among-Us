import { useRef, useState } from "react";
import { PermissionsAndroid, Platform, ScrollView, TextInput, View } from "react-native";
import { useRouter } from "expo-router";
import {
  createAudioPlayer,
  requestRecordingPermissionsAsync,
  setAudioModeAsync,
  useAudioRecorder,
  useAudioRecorderState,
  type RecordingOptions,
  RecordingPresets,
} from "expo-audio";
import { Directory, File, FileMode, Paths } from "expo-file-system";
import { API_URL } from "@/config/env";
import { AudioLevelMeter, Button, Header, Screen, Text } from "@/components/ui";
import { ChunkCutter, framesPerChunk, framesToSeconds, scanAdtsFrames } from "@/features/recording/adts";
import { meteringToLevel } from "@/lib/recording";
import { useTheme } from "@/theme/ThemeProvider";
import { layout, radii, space } from "@/theme/tokens";

// Temporary screen for the ADTS spike (ADR-0033). Delete it once the real recorder exists.

const CHUNK_SECONDS = 30;
const POLL_MILLISECONDS = 2000;

const spikeRecordingOptions: RecordingOptions = {
  ...RecordingPresets.HIGH_QUALITY,
  extension: ".aac",
  sampleRate: 16000,
  numberOfChannels: 1,
  bitRate: 64000,
  isMeteringEnabled: true,
  android: { extension: ".aac", outputFormat: "aac_adts", audioEncoder: "aac", sampleRate: 16000 },
};

// Only the number of the port changes: the laptop that runs the backend also runs scripts/spike_receiver.py.
const defaultLaptopUrl = API_URL.replace(/:\d+$/, ":8765");

const chirpAsset = require("../../assets/audio/sync-chirp.wav");

export default function SpikeScreen() {
  const router = useRouter();
  const { colors } = useTheme();
  const recorder = useAudioRecorder(spikeRecordingOptions);
  const recorderState = useAudioRecorderState(recorder, 250);

  const [lines, setLines] = useState<string[]>([]);
  const [laptopUrl, setLaptopUrl] = useState(defaultLaptopUrl);
  const [hasRecording, setHasRecording] = useState(false);

  const chunkFiles = useRef<File[]>([]);
  const chirpPlays = useRef<{ atSeconds: number }[]>([]);
  const pollTimer = useRef<ReturnType<typeof setInterval> | null>(null);
  const isPolling = useRef(false);
  const recordingStartedAt = useRef(0);
  const lastPollAt = useRef(0);
  const longestPollGap = useRef(0);

  const cutter = useRef<ChunkCutter | null>(null);
  const readUpTo = useRef(0);
  const totalFrames = useRef(0);
  const sampleRate = useRef<number | null>(null);
  const channels = useRef<number | null>(null);
  const lostSyncAt = useRef<number | null>(null);
  const chunkFrameCounts = useRef<number[]>([]);

  const log = (message: string) => setLines((previous) => [...previous, message]);

  const spikeDirectory = new Directory(Paths.document, "spike");

  // Reads whatever the recorder has written since last time and cuts it into chunk files.
  const readNewBytes = () => {
    if (!recorder.uri) return;

    const recordingFile = new File(recorder.uri);
    const handle = recordingFile.open(FileMode.ReadOnly);

    try {
      const available = (handle.size ?? 0) - readUpTo.current;

      if (available <= 0) return;

      handle.offset = readUpTo.current;
      const scan = scanAdtsFrames(handle.readBytes(available));

      readUpTo.current += scan.bytesUsed;
      sampleRate.current = scan.sampleRate ?? sampleRate.current;
      channels.current = scan.channels ?? channels.current;
      if (scan.lostSyncAt !== null && lostSyncAt.current === null) lostSyncAt.current = readUpTo.current;

      if (!cutter.current && sampleRate.current) {
        cutter.current = new ChunkCutter(framesPerChunk(CHUNK_SECONDS, sampleRate.current), saveChunk);
      }

      for (const frame of scan.frames) {
        totalFrames.current += 1;
        cutter.current?.addFrame(frame);
      }
    } finally {
      handle.close();
    }
  };

  const saveChunk = (bytes: Uint8Array, frameCount: number) => {
    const index = chunkFiles.current.length;
    const chunkFile = new File(spikeDirectory, `chunk_${index}.aac`);

    chunkFile.create({ overwrite: true });
    chunkFile.write(bytes);
    chunkFiles.current.push(chunkFile);
    chunkFrameCounts.current.push(frameCount);
    log(`chunk ${index} saved: ${bytes.length} bytes, ${frameCount} frames`);
  };

  const poll = () => {
    if (isPolling.current) return;

    isPolling.current = true;
    const now = Date.now();
    longestPollGap.current = Math.max(longestPollGap.current, now - lastPollAt.current);
    lastPollAt.current = now;

    try {
      readNewBytes();
    } catch (error) {
      log(`read failed: ${String(error)}`);
    } finally {
      isPolling.current = false;
    }
  };

  const start = async () => {
    setLines([]);
    setHasRecording(false);

    const microphone = await requestRecordingPermissionsAsync();

    if (!microphone.granted) {
      log("Microphone permission was refused.");
      return;
    }

    // Background recording starts a foreground service, and Android refuses that without the notification permission.
    if (Platform.OS === "android" && Platform.Version >= 33) {
      await PermissionsAndroid.request(PermissionsAndroid.PERMISSIONS.POST_NOTIFICATIONS);
    }

    if (spikeDirectory.exists) spikeDirectory.delete();
    spikeDirectory.create();

    chunkFiles.current = [];
    chunkFrameCounts.current = [];
    chirpPlays.current = [];
    cutter.current = null;
    readUpTo.current = 0;
    totalFrames.current = 0;
    sampleRate.current = null;
    channels.current = null;
    lostSyncAt.current = null;
    longestPollGap.current = 0;

    try {
      await setAudioModeAsync({
        allowsRecording: true,
        playsInSilentMode: true,
        allowsBackgroundRecording: true,
        interruptionMode: "mixWithOthers",
      });
      await recorder.prepareToRecordAsync();
      log(`recorder file: ${recorder.uri ?? "none"}`);
      recorder.record();
    } catch (error) {
      log(`could not start: ${String(error)}`);
      return;
    }

    recordingStartedAt.current = Date.now();
    lastPollAt.current = Date.now();
    pollTimer.current = setInterval(poll, POLL_MILLISECONDS);
    log("recording started");
  };

  const playChirp = () => {
    const atSeconds = (Date.now() - recordingStartedAt.current) / 1000;
    const player = createAudioPlayer(chirpAsset);

    chirpPlays.current.push({ atSeconds });
    player.play();
    log(`chirp played at about ${atSeconds.toFixed(1)} s`);
  };

  const stop = async () => {
    if (pollTimer.current) clearInterval(pollTimer.current);

    const wallSeconds = (Date.now() - recordingStartedAt.current) / 1000;

    await recorder.stop();
    await setAudioModeAsync({ allowsRecording: false });

    poll();
    cutter.current?.finish();
    setHasRecording(true);

    const recordedFile = recorder.uri ? new File(recorder.uri) : null;
    const rate = sampleRate.current;
    const frameSeconds = rate ? framesToSeconds(totalFrames.current, rate) : 0;
    const chunkSizes = chunkFiles.current.map((file) => file.size ?? 0);

    log("--- result ---");
    log(`sample rate / channels in the file: ${rate} Hz / ${channels.current}`);
    log(`time on the clock: ${wallSeconds.toFixed(2)} s`);
    log(`time counted from frames: ${frameSeconds.toFixed(2)} s`);
    log(`difference (clock minus frames): ${(wallSeconds - frameSeconds).toFixed(2)} s`);
    log(`file size on disk: ${recordedFile?.size ?? "?"} bytes, read by the cutter: ${readUpTo.current} bytes`);
    log(`chunks saved: ${chunkFiles.current.length}, bytes in chunks: ${chunkSizes.reduce((sum, size) => sum + size, 0)}`);
    log(`longest time between two reads: ${(longestPollGap.current / 1000).toFixed(1)} s`);
    log(lostSyncAt.current === null ? "frame boundaries: all good" : `LOST SYNC at byte ${lostSyncAt.current}`);
  };

  const sendToLaptop = async () => {
    try {
      for (let index = 0; index < chunkFiles.current.length; index++) {
        const blob = await (await fetch(chunkFiles.current[index].uri)).blob();

        await fetch(`${laptopUrl}/chunk_${index}.aac`, { method: "PUT", body: blob });
        log(`sent chunk ${index}`);
      }

      const notes = {
        sample_rate: sampleRate.current,
        chunk_frame_counts: chunkFrameCounts.current,
        chirp_plays_seconds_after_start: chirpPlays.current.map((play) => play.atSeconds),
      };

      await fetch(`${laptopUrl}/notes.json`, { method: "PUT", body: JSON.stringify(notes) });
      log("sent notes.json. Run scripts/spike_analyze.py on the laptop.");
    } catch (error) {
      log(`send failed: ${String(error)}`);
    }
  };

  const isRecording = recorderState.isRecording;

  return (
    <Screen>
      <Header title="Recording spike" onBack={() => router.back()} />

      <ScrollView contentContainerStyle={{ padding: layout.screenGutter, gap: space.md }}>
        <View style={{ padding: space.lg, borderRadius: radii.md, backgroundColor: colors.sunken, gap: space.md }}>
          <AudioLevelMeter level={meteringToLevel(recorderState.metering)} state={isRecording ? "capturing" : "idle"} />
          <Text variant="mono" tone={isRecording ? "signal" : "secondary"}>
            {(recorderState.durationMillis / 1000).toFixed(1)} s
          </Text>
        </View>

        <Button label="Start recording" onPress={start} disabled={isRecording} />
        <Button label="Play chirp" variant="secondary" onPress={playChirp} disabled={!isRecording} />
        <Button label="Stop" variant="secondary" onPress={stop} disabled={!isRecording} />

        <Text variant="caption" tone="secondary">Laptop address (same Wi-Fi), running scripts/spike_receiver.py</Text>
        <TextInput
          value={laptopUrl}
          onChangeText={setLaptopUrl}
          autoCapitalize="none"
          autoCorrect={false}
          style={{ color: colors.ink, borderColor: colors.border, borderWidth: 1, borderRadius: radii.md, padding: space.md }}
        />
        <Button label="Send chunks to laptop" variant="secondary" onPress={sendToLaptop} disabled={!hasRecording} />

        {lines.map((line, position) => (
          <Text key={position} variant="mono" tone="secondary">
            {line}
          </Text>
        ))}
      </ScrollView>
    </Screen>
  );
}
