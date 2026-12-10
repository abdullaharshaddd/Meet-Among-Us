import { View } from "react-native";
import {
  STEP_LABEL,
  useMeetingStatus,
  useProcessMeeting,
  useRetryMeeting,
  type FailedStep,
  type MeetingDetail,
} from "@/api/meetings";
import { Badge, Button, Card, Text, useToast } from "@/components/ui";
import { space } from "@/theme/tokens";

const STEPS: FailedStep[] = ["align", "transcript", "summary"];

type StepState = "done" | "running" | "waiting";

const STATE_BADGE: Record<StepState, { label: string; variant: "success" | "warning" | "outline" }> = {
  done: { label: "Done", variant: "success" },
  running: { label: "Running", variant: "warning" },
  waiting: { label: "Waiting", variant: "outline" },
};

function stateOfStep(step: FailedStep, currentStep: FailedStep | null | undefined): StepState {
  const currentIndex = currentStep ? STEPS.indexOf(currentStep) : -1;
  const stepIndex = STEPS.indexOf(step);

  if (currentIndex === -1 || stepIndex > currentIndex) return "waiting";
  if (stepIndex === currentIndex) return "running";

  return "done";
}

export function ProcessingCard({ meeting }: { meeting: MeetingDetail }) {
  const toast = useToast();
  const processMeeting = useProcessMeeting(meeting.id);
  const retry = useRetryMeeting(meeting.id);
  const { data: status } = useMeetingStatus(meeting.id, meeting.status === "processing");

  if (meeting.status === "processing") {
    return (
      <Card style={{ gap: space.md }}>
        <Badge label="Processing" variant="warning" />
        <Text variant="callout" tone="secondary">
          This page updates by itself, so you can leave and come back.
        </Text>
        {STEPS.map((step) => {
          const badge = STATE_BADGE[stateOfStep(step, status?.current_step)];

          return (
            <View key={step} style={{ flexDirection: "row", alignItems: "center", justifyContent: "space-between" }}>
              <Text variant="bodyStrong">{STEP_LABEL[step]}</Text>
              <Badge label={badge.label} variant={badge.variant} />
            </View>
          );
        })}
      </Card>
    );
  }

  if (meeting.status === "failed") {
    const failedStep = meeting.failed_step ? STEP_LABEL[meeting.failed_step].toLowerCase() : "processing";

    return (
      <Card style={{ gap: space.md }}>
        <Badge label="Failed" variant="danger" />
        <Text variant="bodyStrong">Stopped while {failedStep}</Text>
        <Text variant="callout">{meeting.failure_reason ?? "Something went wrong."}</Text>
        <Text variant="caption" tone="secondary">
          What already worked is saved. Retrying only redoes the steps that did not finish.
        </Text>
        {meeting.is_host && (
          <Button label="Retry" variant="secondary" loading={retry.isPending} onPress={() => retry.mutate(undefined, { onError: (error) => toast.show(error.message) })} />
        )}
      </Card>
    );
  }

  return (
    <Card style={{ gap: space.md }}>
      <Badge label="Ready to process" variant="success" />
      <Text variant="callout" tone="secondary">
        Every recording has arrived. Processing normally starts by itself.
        {meeting.is_host ? " If nothing is happening, start it here." : " If nothing happens, ask the host to start it."}
      </Text>
      {meeting.is_host && (
        <Button
          label="Start processing"
          disabled={!meeting.consent_ready}
          loading={processMeeting.isPending}
          onPress={() => processMeeting.mutate(undefined, { onError: (error) => toast.show(error.message) })}
        />
      )}
      {!meeting.consent_ready && (
        <Text variant="caption" tone="secondary">
          Waiting for everyone to agree: {meeting.waiting_for_consent.join(", ")}.
        </Text>
      )}
    </Card>
  );
}
