import { View } from "react-native";
import { useAlignment, type AlignedTrack } from "@/api/meetings";
import { Badge, Card, EmptyState, Skeleton, Text } from "@/components/ui";
import { space } from "@/theme/tokens";

const formatMilliseconds = (value: number) => `${value > 0 ? "+" : ""}${value.toFixed(0)} ms`;

function TrackCard({ track, referenceName }: { track: AlignedTrack; referenceName: string | undefined }) {
  return (
    <Card style={{ gap: space.sm }}>
      <View style={{ flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: space.md }}>
        <View style={{ flexShrink: 1 }}>
          <Text variant="bodyStrong">{track.name}</Text>
          {track.device_label && (
            <Text variant="caption" tone="secondary">
              {track.device_label}
            </Text>
          )}
        </View>
        {track.is_reference && <Badge label="Reference" variant="success" />}
      </View>

      {track.is_reference ? (
        <Text variant="callout" tone="secondary">
          This phone heard the room best. Its recording is the one that was transcribed, and the others are measured against it.
        </Text>
      ) : (
        <>
          <Text variant="mono">
            Offset at the start: {track.offset_ms === null ? "no sync sound heard" : `${formatMilliseconds(track.offset_ms)} from ${referenceName ?? "the reference"}`}
          </Text>
          {track.end_offset_ms !== null && <Text variant="mono">Offset at the end: {formatMilliseconds(track.end_offset_ms)}</Text>}
          <Text variant="mono">Clock drift: {track.drift_ppm === null ? "not enough signal" : `${track.drift_ppm.toFixed(0)} ppm`}</Text>
        </>
      )}
    </Card>
  );
}

export function AlignmentTab({ meetingId }: { meetingId: string }) {
  const { data: alignment, isLoading, isError } = useAlignment(meetingId);

  if (isLoading) return <Skeleton height={space["4xl"]} />;

  if (isError || !alignment) return <EmptyState title="Could not load the alignment" description="Pull down to try again, or reopen the meeting." />;

  if (!alignment.aligned) return <Text variant="callout" tone="secondary">The recordings have not been aligned yet.</Text>;

  if (alignment.tracks.length === 1) {
    return (
      <Card style={{ gap: space.sm }}>
        <Text variant="bodyStrong">Only one phone recorded this meeting</Text>
        <Text variant="callout" tone="secondary">
          There was nothing to line up, so {alignment.tracks[0].name}'s recording was used as it is.
        </Text>
      </Card>
    );
  }

  const referenceName = alignment.tracks.find((track) => track.is_reference)?.name;

  return (
    <View style={{ gap: space.md }}>
      <Text variant="callout" tone="secondary">
        Each phone heard the host's sync sound at a slightly different moment. Offset is how far a phone is from the reference, and drift is how much faster or slower its clock runs.
      </Text>
      {alignment.tracks.map((track) => (
        <TrackCard key={track.name} track={track} referenceName={referenceName} />
      ))}
    </View>
  );
}
