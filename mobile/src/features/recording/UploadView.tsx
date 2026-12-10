import { ScrollView, View } from "react-native";
import { Badge, BilingualText, Button, Card, Header, Screen, Text, useToast } from "@/components/ui";
import { useSkipParticipant, type Tracks } from "@/api/recording";
import { useTheme } from "@/theme/ThemeProvider";
import { layout, radii, space } from "@/theme/tokens";
import { ParticipantList } from "./ParticipantList";
import { useUploadRunner } from "./useUploadRunner";

type Props = { meetingId: string; title: string; tracks: Tracks; onBack: () => void; onOpenMeeting: () => void };

export function UploadView({ meetingId, title, tracks, onBack, onOpenMeeting }: Props) {
  const { colors } = useTheme();
  const toast = useToast();
  const skip = useSkipParticipant(meetingId);

  const me = tracks.participants.find((participant) => participant.is_me);
  const isHost = me?.is_host === true;
  const shouldUpload = me?.track_status === "uploading";
  const upload = useUploadRunner(meetingId, shouldUpload);
  const isReady = tracks.meeting_status === "ready_for_alignment";
  const myUploadIsDone = me?.track_status === "uploaded" || upload.phase === "done";
  const share = upload.totalCount === 0 ? (myUploadIsDone ? 1 : 0) : upload.uploadedCount / upload.totalCount;

  const myCard = () => {
    if (!me || me.track_status === "skipped" || me.track_status === null) {
      return (
        <Card style={{ gap: space.md }}>
          <Badge label="Skipped" variant="outline" />
          <Text variant="callout" tone="secondary">
            You are not part of this recording, so there is nothing to upload from this phone.
          </Text>
        </Card>
      );
    }

    if (isReady) {
      return (
        <Card style={{ gap: space.md }}>
          <Badge label="Ready for alignment" variant="success" />
          <Text variant="callout" tone="secondary">
            Every recording has arrived. Processing starts by itself, and the meeting page shows each step as it runs.
          </Text>
        </Card>
      );
    }

    if (myUploadIsDone) {
      return (
        <Card style={{ gap: space.md }}>
          <Badge label="Uploaded" variant="success" />
          <Text variant="callout" tone="secondary">
            Your recording is safe on the server. Waiting for the others to finish. You can leave this screen.
          </Text>
        </Card>
      );
    }

    return (
      <Card style={{ gap: space.md }}>
        <Badge
          label={upload.phase === "offline" ? "Offline" : upload.phase === "waiting_to_retry" ? "Retrying" : "Uploading"}
          variant={upload.phase === "uploading" ? "warning" : "outline"}
        />

        <View style={{ height: space.sm, borderRadius: radii.pill, backgroundColor: colors.sunken, overflow: "hidden" }}>
          <View style={{ height: space.sm, width: `${Math.round(share * 100)}%`, backgroundColor: colors.ink }} />
        </View>

        <Text variant="mono" tone="secondary">
          {upload.uploadedCount} of {upload.totalCount} chunks uploaded
        </Text>

        {upload.totalCount === 0 && (
          <Text variant="callout" tone="secondary">
            This phone has no recording to upload. Ask the host to skip you.
          </Text>
        )}

        {upload.phase === "offline" && (
          <Text variant="callout" tone="secondary">
            No connection. Uploading starts again by itself when you are back online. Nothing is lost.
          </Text>
        )}

        {upload.phase === "waiting_to_retry" && (
          <Text variant="callout" tone="danger">
            {upload.errorMessage ?? "The upload failed."}. Trying again in a moment.
          </Text>
        )}

        <Text variant="caption" tone="secondary">
          Keep the app open. If it closes, uploading carries on from where it stopped when you open it again.
        </Text>

        <Button label="Retry now" variant="secondary" disabled={upload.phase === "offline"} onPress={upload.retryNow} />
      </Card>
    );
  };

  return (
    <Screen>
      <Header title="Upload" onBack={onBack} />

      <ScrollView contentContainerStyle={{ paddingHorizontal: layout.screenGutter, paddingTop: space.lg, paddingBottom: space["5xl"], gap: space.md }}>
        <BilingualText variant="displayLg">{title}</BilingualText>

        {myCard()}

        {isHost && (
          <ParticipantList
            title="Everyone"
            participants={tracks.participants}
            detail={(participant) => (participant.track_status ? participant.total_chunks === null ? `${participant.chunks_received} chunks uploaded` : `${participant.chunks_received} of ${participant.total_chunks} chunks` : null)}
            canSkip={(participant) => !participant.is_host && participant.track_status !== null && participant.track_status !== "uploaded" && participant.track_status !== "skipped"}
            onSkip={(participant) => skip.mutate(participant.attendee_id, { onError: (error) => toast.show(error.message) })}
            skippingId={skip.isPending ? skip.variables : null}
          />
        )}

        <Button label={isReady ? "Watch processing" : "Back to the meeting"} variant={isReady ? "primary" : "secondary"} onPress={onOpenMeeting} />
      </ScrollView>
    </Screen>
  );
}
