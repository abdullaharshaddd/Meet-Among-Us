import { useState } from "react";
import { ScrollView, View } from "react-native";
import { useLocalSearchParams, useRouter } from "expo-router";
import { useAddProjectMember, useProjectMembers, type ProjectRole } from "@/api/projects";
import { useActiveWorkspace, useMembers } from "@/api/workspaces";
import { Button, Card, EmptyState, Header, LargeTitle, Screen, Skeleton, Text, useToast } from "@/components/ui";
import { layout, space } from "@/theme/tokens";

// Pick from the workspace's own members: someone who is not in the workspace cannot be added to a project.
export default function AddProjectMemberScreen() {
  const router = useRouter();
  const toast = useToast();
  const { id } = useLocalSearchParams<{ id: string }>();
  const { workspace } = useActiveWorkspace();
  const { data: workspaceMembers, isLoading } = useMembers(workspace?.id);
  const { data: projectMembers } = useProjectMembers(id);
  const add = useAddProjectMember(id);
  const [role, setRole] = useState<ProjectRole>("member");

  const inProject = new Set((projectMembers ?? []).map((member) => member.user_id));
  const candidates = (workspaceMembers ?? []).filter((member) => !inProject.has(member.user_id));

  return (
    <Screen>
      <Header title="Add member" onBack={() => router.back()} />

      <ScrollView contentContainerStyle={{ paddingHorizontal: layout.screenGutter, paddingTop: space.lg, paddingBottom: space["5xl"], gap: layout.sectionGap }}>
        <LargeTitle>Add member</LargeTitle>

        <View style={{ gap: space.sm }}>
          <Text variant="label" tone="secondary">
            Add them as
          </Text>
          <View style={{ flexDirection: "row", gap: space.sm }}>
            <Button label="Member" variant={role === "member" ? "primary" : "secondary"} size="sm" fullWidth={false} onPress={() => setRole("member")} />
            <Button label="Lead" variant={role === "lead" ? "primary" : "secondary"} size="sm" fullWidth={false} onPress={() => setRole("lead")} />
          </View>
        </View>

        {isLoading && <Skeleton height={space["4xl"]} />}

        {!isLoading && candidates.length === 0 && (
          <EmptyState title="Everyone is already in" description="Everyone in this workspace is in the project. Invite someone to the workspace first to add them." />
        )}

        <View style={{ gap: layout.cardGap }}>
          {candidates.map((member) => (
            <Card key={member.user_id} style={{ flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: space.md }}>
              <Text variant="bodyStrong" style={{ flexShrink: 1 }}>
                {member.display_name}
              </Text>
              <Button
                label="Add"
                variant="secondary"
                size="sm"
                fullWidth={false}
                loading={add.isPending && add.variables?.userId === member.user_id}
                onPress={() =>
                  add.mutate({ userId: member.user_id, role }, { onSuccess: () => toast.show(`${member.display_name} added`), onError: (error) => toast.show(error.message) })
                }
              />
            </Card>
          ))}
        </View>
      </ScrollView>
    </Screen>
  );
}
