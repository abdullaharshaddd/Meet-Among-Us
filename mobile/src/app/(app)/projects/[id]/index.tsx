import { useState } from "react";
import { ScrollView, View } from "react-native";
import { useLocalSearchParams, useRouter } from "expo-router";
import { STATUS_LABEL, type MeetingListItem, type MeetingStatus } from "@/api/meetings";
import {
  useChangeProjectRole,
  useProject,
  useProjectMeetings,
  useProjectMembers,
  useRemoveProjectMember,
  type ProjectMember,
} from "@/api/projects";
import {
  Badge,
  BottomSheet,
  Button,
  Card,
  EmptyState,
  Header,
  LargeTitle,
  MeetingCard,
  Screen,
  Skeleton,
  Text,
  useToast,
  type MeetingCardStatus,
} from "@/components/ui";
import { formatWhen } from "@/lib/format";
import { layout, radii, sizes, space } from "@/theme/tokens";

const CARD_STATUS: Record<MeetingStatus, MeetingCardStatus> = {
  waiting_for_audio: "upcoming",
  lobby: "upcoming",
  recording: "live",
  uploading: "processing",
  ready_for_alignment: "processing",
  processing: "processing",
  done: "ready",
  failed: "failed",
};

// One project: its meetings, and who is in it. Leads, owners and admins manage the members here.
export default function ProjectScreen() {
  const router = useRouter();
  const toast = useToast();
  const { id } = useLocalSearchParams<{ id: string }>();
  const { data: project, isLoading, isError } = useProject(id);
  const { data: meetings, isLoading: meetingsLoading } = useProjectMeetings(id);
  const { data: members } = useProjectMembers(id);
  const changeRole = useChangeProjectRole(id);
  const removeMember = useRemoveProjectMember(id);
  const [pendingRemove, setPendingRemove] = useState<ProjectMember | null>(null);

  const fail = (error: Error) => toast.show(error.message);
  const canManage = project?.can_manage_members ?? false;
  const archived = project?.archived_at != null;
  const leads = (members ?? []).filter((member) => member.role === "lead");
  const others = (members ?? []).filter((member) => member.role !== "lead");

  if (isLoading) {
    return (
      <Screen>
        <Header onBack={() => router.back()} />
        <View style={{ paddingHorizontal: layout.screenGutter, paddingTop: space.lg }}>
          <Skeleton height={sizes.skeletonCard} radius={radii.md} />
        </View>
      </Screen>
    );
  }

  // A project the person cannot see is a 404 from the server, so it looks the same as one that does not exist.
  if (isError || !project) {
    return (
      <Screen>
        <Header onBack={() => router.back()} />
        <View style={{ paddingHorizontal: layout.screenGutter }}>
          <EmptyState
            title="Project not found"
            description="It may have been deleted, or you may not be in it."
            action={{ label: "Back to projects", onPress: () => router.replace("/(app)/projects") }}
          />
        </View>
      </Screen>
    );
  }

  const renderMeeting = (meeting: MeetingListItem) => (
    <MeetingCard
      key={meeting.id}
      title={meeting.title}
      whenLabel={formatWhen(new Date(meeting.created_at))}
      subtitle={`Hosted by ${meeting.host_name} · ${meeting.attendee_count} ${meeting.attendee_count === 1 ? "person" : "people"} · ${STATUS_LABEL[meeting.status]}`}
      people={[]}
      status={CARD_STATUS[meeting.status]}
      onPress={() => router.push({ pathname: "/(app)/meetings/[id]", params: { id: meeting.id } })}
    />
  );

  const memberRow = (member: ProjectMember) => (
    <Card key={member.user_id} style={{ gap: space.sm }}>
      <View style={{ flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: space.md }}>
        <Text variant="bodyStrong" style={{ flexShrink: 1 }}>
          {member.display_name}
          {member.is_me ? " (you)" : ""}
        </Text>
        <Badge label={member.role === "lead" ? "Lead" : "Member"} variant={member.role === "lead" ? "success" : "outline"} />
      </View>

      {canManage && !archived && (
        <View style={{ flexDirection: "row", flexWrap: "wrap", gap: space.sm }}>
          <Button
            label={member.role === "lead" ? "Make member" : "Make lead"}
            variant="secondary"
            size="sm"
            fullWidth={false}
            onPress={() => changeRole.mutate({ userId: member.user_id, role: member.role === "lead" ? "member" : "lead" }, { onError: fail })}
          />
          <Button label="Remove" variant="dangerText" size="sm" fullWidth={false} onPress={() => setPendingRemove(member)} />
        </View>
      )}
    </Card>
  );

  return (
    <Screen>
      <Header title={project.name} onBack={() => router.back()} />

      <ScrollView contentContainerStyle={{ paddingHorizontal: layout.screenGutter, paddingTop: space.lg, paddingBottom: space["5xl"], gap: layout.sectionGap }}>
        <View style={{ gap: space.sm }}>
          <LargeTitle>{project.name}</LargeTitle>
          {project.description && (
            <Text variant="callout" tone="secondary">
              {project.description}
            </Text>
          )}
          {archived && <Badge label="Archived · read only" variant="outline" />}
        </View>

        <View style={{ gap: layout.cardGap }}>
          <Text variant="label" tone="secondary">
            Meetings
          </Text>
          {!archived && <Button label="New meeting" onPress={() => router.push({ pathname: "/(app)/meetings/new", params: { projectId: project.id } })} />}
          {meetingsLoading && <Skeleton height={sizes.skeletonCard} radius={radii.md} />}
          {!meetingsLoading && (meetings ?? []).length === 0 && (
            <Text variant="callout" tone="secondary">
              No meetings in this project yet.
            </Text>
          )}
          {(meetings ?? []).map(renderMeeting)}
        </View>

        <View style={{ gap: layout.cardGap }}>
          <Text variant="label" tone="secondary">
            Members
          </Text>
          {canManage && !archived && (
            <Button
              label="Add member"
              variant="secondary"
              onPress={() => router.push({ pathname: "/(app)/projects/[id]/add-member", params: { id: project.id } })}
            />
          )}
          {leads.length === 0 && (
            <Text variant="callout" tone="secondary">
              No lead yet. Workspace owners and admins can manage this project.
            </Text>
          )}
          {leads.map(memberRow)}
          {others.map(memberRow)}
        </View>
      </ScrollView>

      <BottomSheet visible={pendingRemove !== null} onClose={() => setPendingRemove(null)} title={`Remove ${pendingRemove?.display_name ?? ""}?`}>
        <Text variant="callout" tone="secondary">
          They lose access to this project and its meetings. Recordings they already uploaded stay with the meetings.
        </Text>
        <Button
          label="Remove"
          variant="dangerText"
          loading={removeMember.isPending}
          onPress={() => {
            if (!pendingRemove) return;

            removeMember.mutate(pendingRemove.user_id, { onSuccess: () => setPendingRemove(null), onError: fail });
          }}
        />
        <Button label="Cancel" variant="secondary" onPress={() => setPendingRemove(null)} />
      </BottomSheet>
    </Screen>
  );
}
