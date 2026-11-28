import { ScrollView, View } from "react-native";
import { Badge, BilingualText, BottomDock, Button, Card, Header, Screen, Text, useDockClearance, useToast } from "@/components/ui";
import { useBeginRecording, useSkipParticipant, type Tracks } from "@/api/recording";
import { layout, space } from "@/theme/tokens";
import { ParticipantList } from "./ParticipantList";

type Props = { meetingId: string; title: string; tracks: Tracks; onBack: () => void };

export function LobbyView({ meetingId, title, tracks, onBack }: Props) {
  const toast = useToast();
  const dockClearance = useDockClearance(false);
  const beginRecording = useBeginRecording(meetingId);
  const skip = useSkipParticipant(meetingId);
  const isHost = tracks.participants.some((participant) => participant.is_me && participant.is_host);
  const joinedCount = tracks.participants.filter((participant) => participant.track_status === "joined").length;

  return (
    <Screen>
      <Header title="Lobby" onBack={onBack} />

      <ScrollView contentContainerStyle={{ paddingHorizontal: layout.screenGutter, paddingTop: space.lg, paddingBottom: dockClearance + space["4xl"], gap: space.md }}>
        <BilingualText variant="displayLg">{title}</BilingualText>
        <Text variant="mono" tone="secondary">
          {joinedCount} of {tracks.participants.length} joined
        </Text>

        <Card style={{ gap: space.md }}>
          <Badge label="Lobby open" variant="outline" />
          <Text variant="callout" tone="secondary">
            {isHost
              ? "Ask everyone to open the meeting and tap Join. Nobody can join after you begin recording. Skip anyone who is not coming."
              : "Waiting for the host to begin. Keep this screen open and put your phone on the table."}
          </Text>
        </Card>

        <ParticipantList
          title={`People · ${tracks.participants.length}`}
          participants={tracks.participants}
          canSkip={(participant) => isHost && !participant.is_host && participant.track_status !== "skipped"}
          onSkip={(participant) => skip.mutate(participant.attendee_id, { onError: (error) => toast.show(error.message) })}
          skippingId={skip.isPending ? skip.variables : null}
        />
      </ScrollView>

      {isHost && (
        <BottomDock aboveTabBar={false}>
          <View>
            <Button
              label="Begin recording"
              variant="signal"
              loading={beginRecording.isPending}
              onPress={() => beginRecording.mutate(undefined, { onError: (error) => toast.show(error.message) })}
            />
          </View>
        </BottomDock>
      )}
    </Screen>
  );
}
