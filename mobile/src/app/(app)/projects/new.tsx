import { useState } from "react";
import { ScrollView, View } from "react-native";
import { useRouter } from "expo-router";
import { useCreateProject } from "@/api/projects";
import { useActiveWorkspace, useMembers } from "@/api/workspaces";
import { Button, Card, Checkbox, Header, Input, LargeTitle, Screen, Text } from "@/components/ui";
import { useAuthStore } from "@/store/authStore";
import { layout, space } from "@/theme/tokens";

// Owners and admins start a project here: a name, who is in it, and who leads it. Owners and admins see every
// project anyway, so they are not added unless they pick themselves.
export default function NewProjectScreen() {
  const router = useRouter();
  const { workspace } = useActiveWorkspace();
  const { data: members, isLoading } = useMembers(workspace?.id);
  const me = useAuthStore((state) => state.user);
  const create = useCreateProject(workspace?.id);

  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [picked, setPicked] = useState<string[]>([]);
  const [leadId, setLeadId] = useState<string | null>(null);

  const toggle = (userId: string, checked: boolean) => {
    setPicked(checked ? [...picked, userId] : picked.filter((id) => id !== userId));

    if (!checked && leadId === userId) setLeadId(null);
  };

  const submit = () => {
    create.mutate(
      { name: name.trim(), description: description.trim() || null, lead_user_id: leadId, member_user_ids: picked.filter((id) => id !== leadId) },
      { onSuccess: (project) => router.replace({ pathname: "/(app)/projects/[id]", params: { id: project.id } }) },
    );
  };

  return (
    <Screen>
      <Header title="New project" onBack={() => router.back()} />

      <ScrollView contentContainerStyle={{ paddingHorizontal: layout.screenGutter, paddingTop: space.lg, paddingBottom: space["5xl"], gap: layout.sectionGap }} keyboardShouldPersistTaps="handled">
        <LargeTitle>New project</LargeTitle>

        <Input label="Name" value={name} onChangeText={setName} placeholder="Apollo" autoFocus />
        <Input label="Description (optional)" value={description} onChangeText={setDescription} />

        <View style={{ gap: space.sm }}>
          <Text variant="label" tone="secondary">
            Who is in it
          </Text>
          {isLoading && (
            <Text variant="callout" tone="secondary">
              Loading your team…
            </Text>
          )}
          {(members ?? []).map((member) => {
            const isPicked = picked.includes(member.user_id);

            return (
              <Card key={member.user_id} style={{ gap: space.sm }}>
                <View style={{ flexDirection: "row", alignItems: "center", gap: space.md }}>
                  <Checkbox label={member.display_name} checked={isPicked} onChange={(checked) => toggle(member.user_id, checked)} />
                  <Text variant="body" onPress={() => toggle(member.user_id, !isPicked)}>
                    {member.display_name}
                    {member.user_id === me?.id ? " (you)" : ""}
                  </Text>
                </View>
                {isPicked && (
                  <Button
                    label={leadId === member.user_id ? "Lead ✓" : "Make lead"}
                    variant={leadId === member.user_id ? "primary" : "secondary"}
                    size="sm"
                    fullWidth={false}
                    onPress={() => setLeadId(leadId === member.user_id ? null : member.user_id)}
                  />
                )}
              </Card>
            );
          })}
        </View>

        {create.isError && (
          <Text variant="callout" tone="danger">
            {create.error instanceof Error ? create.error.message : "Couldn't create the project."}
          </Text>
        )}

        <Button label="Create project" loading={create.isPending} disabled={name.trim().length === 0 || create.isPending} onPress={submit} />
      </ScrollView>
    </Screen>
  );
}
