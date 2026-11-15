import { View } from "react-native";
import type { Participant } from "@/api/recording";
import { Badge, Button, Card, Text } from "@/components/ui";
import { space } from "@/theme/tokens";

export const TRACK_LABEL: Record<string, string> = {
  joined: "Joined",
  recording: "Recording",
  uploading: "Uploading",
  uploaded: "Uploaded",
  skipped: "Skipped",
  aligned: "Aligned",
  failed: "Failed",
};

type Props = {
  participants: Participant[];
  title: string;
  // Shown for a person the host may stop waiting for. Returns nothing to show no button for that person.
  canSkip?: (participant: Participant) => boolean;
  onSkip?: (participant: Participant) => void;
  skippingId?: string | null;
  // The line under the name, for example "3 of 8 chunks".
  detail?: (participant: Participant) => string | null;
};

export function ParticipantList({ participants, title, canSkip, onSkip, skippingId, detail }: Props) {
  return (
    <Card style={{ gap: space.md }}>
      <Text variant="label" tone="secondary">
        {title}
      </Text>

      {participants.map((participant) => {
        const status = participant.track_status ? TRACK_LABEL[participant.track_status] : "Not joined";

        return (
          <View key={participant.attendee_id} style={{ flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: space.md }}>
            <View style={{ flexShrink: 1, gap: space.xxs }}>
              <Text variant="bodyStrong">
                {participant.name}
                {participant.is_me ? " (you)" : ""}
              </Text>
              <Text variant="caption" tone="secondary">
                {[participant.is_host ? "Host" : null, detail?.(participant)].filter(Boolean).join(" · ")}
              </Text>
            </View>

            <View style={{ flexDirection: "row", alignItems: "center", gap: space.sm }}>
              <Badge label={status} variant={participant.track_status === "uploaded" || participant.track_status === "recording" ? "success" : "outline"} />
              {canSkip?.(participant) && (
                <Button
                  label="Skip"
                  variant="ghost"
                  size="sm"
                  fullWidth={false}
                  loading={skippingId === participant.attendee_id}
                  onPress={() => onSkip?.(participant)}
                />
              )}
            </View>
          </View>
        );
      })}
    </Card>
  );
}
