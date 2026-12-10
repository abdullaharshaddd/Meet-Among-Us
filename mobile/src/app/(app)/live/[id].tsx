import { useEffect, useState } from "react";
import { Platform, View } from "react-native";
import { useLocalSearchParams, useRouter } from "expo-router";
import { useMeeting } from "@/api/meetings";
import { useTracks } from "@/api/recording";
import { Button, EmptyState, Header, Screen, Skeleton } from "@/components/ui";
import { LobbyView } from "@/features/recording/LobbyView";
import { RecordingView } from "@/features/recording/RecordingView";
import { UploadView } from "@/features/recording/UploadView";
import { layout, space } from "@/theme/tokens";

export default function LiveRoute() {
  const router = useRouter();

  // The microphone, the chunk files and the upload queue only exist in the mobile app.
  if (Platform.OS === "web") {
    return (
      <Screen>
        <Header title="Recording" onBack={() => router.back()} />
        <View style={{ paddingHorizontal: layout.screenGutter }}>
          <EmptyState title="Recording works in the mobile app" description="Open this meeting in the Meet Among Us app on your phone to join, record or upload. The browser can only show the meeting and its results." />
        </View>
      </Screen>
    );
  }

  return <LiveMeetingScreen />;
}

// One route for the whole recording: the meeting status decides which view shows (ADR-0034).
function LiveMeetingScreen() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const router = useRouter();
  const { data: tracks, isError } = useTracks(id);
  const { data: meeting } = useMeeting(id);
  // True while this phone's microphone is on. The recording view stays up until it is off, even if the host has
  // already ended the meeting, so the last chunk is never cut off by the screen changing.
  const [isRecordingHere, setIsRecordingHere] = useState(false);

  const openMeeting = () => router.replace({ pathname: "/(app)/meetings/[id]", params: { id } });
  const meetingStatus = tracks?.meeting_status;
  const hasMovedOn = meetingStatus === "processing" || meetingStatus === "done" || meetingStatus === "failed";

  // Once the upload is finished the meeting page is where processing and the result are shown.
  useEffect(() => {
    if (hasMovedOn && !isRecordingHere) router.replace({ pathname: "/(app)/meetings/[id]", params: { id } });
  }, [hasMovedOn, isRecordingHere, router, id]);

  if (isError) {
    return (
      <Screen>
        <Header title="Meeting" onBack={() => router.back()} />
        <View style={{ paddingHorizontal: layout.screenGutter }}>
          <EmptyState title="Meeting not found" description="It may not exist, or you may not be in it." action={{ label: "Back to meetings", onPress: () => router.replace("/(app)/meetings") }} />
        </View>
      </Screen>
    );
  }

  if (!tracks) {
    return (
      <Screen>
        <Header title="Meeting" onBack={() => router.back()} />
        <View style={{ paddingHorizontal: layout.screenGutter, gap: space.md }}>
          <Skeleton height={space.xl} width="60%" />
          <Skeleton height={space["4xl"]} />
        </View>
      </Screen>
    );
  }

  const title = meeting?.title ?? "Meeting";

  if (tracks.meeting_status === "lobby") return <LobbyView meetingId={id} title={title} tracks={tracks} onBack={openMeeting} />;

  if (tracks.meeting_status === "recording" || isRecordingHere) {
    return <RecordingView meetingId={id} tracks={tracks} onBack={openMeeting} onRecordingChange={setIsRecordingHere} />;
  }

  if (tracks.meeting_status === "uploading" || tracks.meeting_status === "ready_for_alignment") {
    return <UploadView meetingId={id} title={title} tracks={tracks} onBack={openMeeting} onOpenMeeting={openMeeting} />;
  }

  return (
    <Screen>
      <Header title="Meeting" onBack={openMeeting} />
      <View style={{ paddingHorizontal: layout.screenGutter, gap: space.md }}>
        <EmptyState title="Nothing is recording" description="This meeting is not in the lobby or recording. Open the meeting to see where it is." />
        <Button label="Back to the meeting" variant="secondary" onPress={openMeeting} />
      </View>
    </Screen>
  );
}
