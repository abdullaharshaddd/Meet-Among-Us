import { useEffect, useRef, useState } from "react";
import { ScrollView, View } from "react-native";
import { AudioLevelMeter, BottomDock, BottomSheet, Button, Card, Header, Screen, Text, useDockClearance, useToast } from "@/components/ui";
import { reportBeacon, reportRecordingStarted, useEndMeeting, useSkipParticipant, type Tracks } from "@/api/recording";
import { formatClock, meteringToLevel } from "@/lib/recording";
import { useTheme } from "@/theme/ThemeProvider";
import { layout, radii, space } from "@/theme/tokens";
import { CHIRP_SECONDS, playChirp } from "./beacon";
import { ParticipantList } from "./ParticipantList";
import { useChunkRecorder } from "./useChunkRecorder";

// A meeting is two hours at most (CLAUDE.md). The host phone ends it at the limit.
const MEETING_LIMIT_MILLISECONDS = 2 * 60 * 60 * 1000;
// The chirp is heard, then the recording keeps running a moment so the end of it is not cut off.
const AFTER_CHIRP_MILLISECONDS = 2000;
// A little time for the other phones to settle before the first chirp.
const BEFORE_FIRST_CHIRP_MILLISECONDS = 1500;

// onRecordingChange lets the screen above keep this view on show until the microphone has really stopped.
type Props = { meetingId: string; tracks: Tracks; onBack: () => void; onRecordingChange: (isRecording: boolean) => void };

export function RecordingView({ meetingId, tracks, onBack, onRecordingChange }: Props) {
  const { colors } = useTheme();
  const toast = useToast();
  const dockClearance = useDockClearance(false);
  const recorder = useChunkRecorder(meetingId);
  const endMeeting = useEndMeeting(meetingId);
  const skip = useSkipParticipant(meetingId);

  const me = tracks.participants.find((participant) => participant.is_me);
  const isHost = me?.is_host === true;
  const isPartOfRecording = me?.track_status === "joined" || me?.track_status === "recording";

  const [isConfirmingEnd, setIsConfirmingEnd] = useState(false);
  const [endStep, setEndStep] = useState<"idle" | "chirping" | "closing" | "failed">("idle");
  const [hasPlayedStartChirp, setHasPlayedStartChirp] = useState(false);
  const hasStarted = useRef(false);

  // Start recording as soon as this screen opens in the recording state, then tell the server.
  useEffect(() => {
    if (hasStarted.current || !isPartOfRecording) return;

    hasStarted.current = true;

    void recorder.start().then(async (didStart) => {
      if (!didStart) return;

      onRecordingChange(true);

      try {
        await reportRecordingStarted(meetingId);
      } catch {
        toast.show("Recording, but the host could not be told yet.");
      }
    });
  }, [isPartOfRecording]);

  // The host phone plays the first chirp once every joined phone is recording.
  useEffect(() => {
    if (!isHost || hasPlayedStartChirp || !tracks.everyone_recording || !recorder.isRecording) return;

    setHasPlayedStartChirp(true);

    const timer = setTimeout(() => {
      playChirp();
      void reportBeacon(meetingId, "start").catch(() => toast.show("The chirp played, but the server was not told."));
    }, BEFORE_FIRST_CHIRP_MILLISECONDS);

    return () => clearTimeout(timer);
  }, [isHost, tracks.everyone_recording, recorder.isRecording, hasPlayedStartChirp]);

  // Everyone else stops by themselves when the host ends the meeting.
  useEffect(() => {
    if (tracks.meeting_status !== "recording" && recorder.isRecording) void recorder.stop().then(() => onRecordingChange(false));
  }, [tracks.meeting_status, recorder.isRecording]);

  const playManualBeacon = () => {
    playChirp();
    void reportBeacon(meetingId, "manual").catch(() => toast.show("The chirp played, but the server was not told."));
  };

  const closeMeeting = () => {
    endMeeting.mutate(undefined, {
      onSuccess: () => setEndStep("idle"),
      onError: (error) => {
        setEndStep("failed");
        toast.show(error.message);
      },
    });
  };

  const endTheMeeting = async () => {
    setIsConfirmingEnd(false);
    setEndStep("chirping");
    playChirp();
    void reportBeacon(meetingId, "end").catch(() => toast.show("The chirp played, but the server was not told."));

    await new Promise((resolve) => setTimeout(resolve, CHIRP_SECONDS * 1000 + AFTER_CHIRP_MILLISECONDS));

    setEndStep("closing");
    await recorder.stop();
    onRecordingChange(false);
    closeMeeting();
  };

  useEffect(() => {
    if (isHost && recorder.durationMillis >= MEETING_LIMIT_MILLISECONDS && endStep === "idle") void endTheMeeting();
  }, [isHost, recorder.durationMillis]);

  if (!me || me.track_status === "skipped" || me.track_status === null) {
    return (
      <Screen>
        <Header title="Recording" onBack={onBack} />
        <View style={{ padding: layout.screenGutter }}>
          <Text variant="callout" tone="secondary">
            You are not part of this recording. Joining closed when the host began.
          </Text>
        </View>
      </Screen>
    );
  }

  const waitingFor = tracks.participants.filter((participant) => participant.track_status === "joined").length;
  const isEnding = endStep === "chirping" || endStep === "closing";

  return (
    <Screen>
      <Header title="Recording" onBack={onBack} />

      <ScrollView contentContainerStyle={{ paddingHorizontal: layout.screenGutter, paddingTop: space.lg, paddingBottom: dockClearance + space["4xl"], gap: space.md }}>
        <View style={{ flexDirection: "row", alignItems: "center", gap: space.sm }}>
          <View style={{ width: space.md, height: space.md, borderRadius: radii.pill, backgroundColor: recorder.isRecording ? colors.signal : colors.borderStrong }} />
          <Text variant="label" tone={recorder.isRecording ? "signal" : "secondary"}>
            {recorder.isRecording ? "Recording" : "Starting the microphone"}
          </Text>
        </View>

        <Text variant="displayLg">{formatClock(recorder.durationMillis)}</Text>

        <View style={{ padding: space.lg, borderRadius: radii.md, backgroundColor: colors.sunken }}>
          <AudioLevelMeter level={meteringToLevel(recorder.metering)} state={recorder.isRecording ? "capturing" : "idle"} />
        </View>

        <Card style={{ gap: space.sm }}>
          <Text variant="label" tone="secondary">
            Keep going
          </Text>
          <Text variant="callout" tone="secondary">
            Keep this phone on the table near you and leave the app open. Locking the screen is fine, the recording continues.
          </Text>
        </Card>

        {recorder.errorMessage && (
          <Text variant="callout" tone="danger">
            {recorder.errorMessage}
          </Text>
        )}

        {isHost && !hasPlayedStartChirp && (
          <Text variant="callout" tone="secondary">
            {waitingFor > 0 ? `Waiting for ${waitingFor} phone${waitingFor === 1 ? "" : "s"} to start recording, then the sync chirp plays.` : "The sync chirp plays in a moment."}
          </Text>
        )}

        {isHost && (
          <ParticipantList
            title="Phones"
            participants={tracks.participants}
            canSkip={(participant) => !participant.is_host && participant.track_status === "joined"}
            onSkip={(participant) => skip.mutate(participant.attendee_id, { onError: (error) => toast.show(error.message) })}
            skippingId={skip.isPending ? skip.variables : null}
          />
        )}

        {endStep === "failed" && (
          <Text variant="callout" tone="danger">
            Your recording is saved, but the meeting could not be ended on the server. Check your connection and try again.
          </Text>
        )}
      </ScrollView>

      {isHost && (
        <BottomDock aboveTabBar={false}>
          <View style={{ gap: space.sm }}>
            {endStep === "failed" ? (
              <Button label="Try again" loading={endMeeting.isPending} onPress={closeMeeting} />
            ) : (
              <>
                <Button label="Play beacon" variant="secondary" disabled={!recorder.isRecording || isEnding} onPress={playManualBeacon} />
                <Button label={isEnding ? "Ending…" : "End meeting"} variant="signal" disabled={isEnding || !recorder.isRecording} onPress={() => setIsConfirmingEnd(true)} />
              </>
            )}
          </View>
        </BottomDock>
      )}

      <BottomSheet visible={isConfirmingEnd} onClose={() => setIsConfirmingEnd(false)} title="End the meeting?">
        <Text variant="callout" tone="secondary">
          A closing chirp plays, then every phone stops recording and uploads its audio. This cannot be undone.
        </Text>
        <Button label="End meeting" variant="dangerText" haptic="destructive" onPress={endTheMeeting} />
        <Button label="Keep recording" variant="secondary" onPress={() => setIsConfirmingEnd(false)} />
      </BottomSheet>
    </Screen>
  );
}
