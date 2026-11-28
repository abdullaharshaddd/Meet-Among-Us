import { ScrollView, View } from "react-native";
import { useRouter } from "expo-router";
import { useProjects, type Project } from "@/api/projects";
import { useActiveWorkspace } from "@/api/workspaces";
import { Badge, Button, Card, EmptyState, Header, LargeTitle, Screen, Skeleton, Text, WorkspaceSwitcher } from "@/components/ui";
import { layout, radii, sizes, space } from "@/theme/tokens";

// The projects this person can see in the active workspace. Owners and admins see all of them and can start a new
// one; everyone else sees only the projects they were added to.
export default function ProjectsScreen() {
  const router = useRouter();
  const { workspace, isLoading: workspacesLoading } = useActiveWorkspace();
  const { data: projects, isLoading, isError, refetch } = useProjects(workspace?.id);
  const isAdmin = workspace?.my_role === "owner" || workspace?.my_role === "admin";

  const open = (project: Project) => router.push({ pathname: "/(app)/projects/[id]", params: { id: project.id } });

  const body = () => {
    if (workspacesLoading || isLoading) {
      return (
        <View style={{ gap: layout.cardGap }}>
          <Skeleton height={sizes.skeletonCard} radius={radii.md} />
          <Skeleton height={sizes.skeletonCard} radius={radii.md} />
        </View>
      );
    }

    if (isError) {
      return <EmptyState title="Couldn't load projects" description="Check the connection and try again." action={{ label: "Try again", onPress: () => void refetch() }} />;
    }

    if ((projects ?? []).length === 0) {
      return (
        <EmptyState
          title="No projects yet"
          description={isAdmin ? "A project groups meetings and decides who sees them. Create one and add the people it is for." : "You will see a project here once a workspace admin or project lead adds you to it."}
          action={isAdmin ? { label: "New project", onPress: () => router.push("/(app)/projects/new") } : undefined}
        />
      );
    }

    return (
      <View style={{ gap: layout.cardGap }}>
        {(projects ?? []).map((project) => (
          <Card key={project.id} onPress={() => open(project)} style={{ gap: space.xs }}>
            <View style={{ flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: space.md }}>
              <Text variant="headline" style={{ flexShrink: 1 }}>
                {project.name}
              </Text>
              {project.archived_at ? <Badge label="Archived" variant="outline" /> : project.my_role === "lead" ? <Badge label="Lead" variant="success" /> : null}
            </View>
            {project.description && (
              <Text variant="callout" tone="secondary" numberOfLines={2}>
                {project.description}
              </Text>
            )}
            <Text variant="mono" tone="secondary">
              {project.meeting_count} {project.meeting_count === 1 ? "meeting" : "meetings"} · {project.member_count} {project.member_count === 1 ? "person" : "people"}
            </Text>
          </Card>
        ))}
      </View>
    );
  };

  return (
    <Screen>
      <Header title="Projects" onBack={() => router.back()} />

      <ScrollView contentContainerStyle={{ paddingHorizontal: layout.screenGutter, paddingTop: space.lg, paddingBottom: space["5xl"], gap: layout.sectionGap }}>
        <LargeTitle>Projects</LargeTitle>
        <WorkspaceSwitcher />
        {isAdmin && (projects ?? []).length > 0 && <Button label="New project" onPress={() => router.push("/(app)/projects/new")} />}
        {body()}
      </ScrollView>
    </Screen>
  );
}
