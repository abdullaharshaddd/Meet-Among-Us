import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, unwrap } from "./client";
import type { components } from "./types.gen";

export type Project = components["schemas"]["ProjectResponse"];
export type ProjectMember = components["schemas"]["ProjectMemberResponse"];
export type ProjectRole = components["schemas"]["ProjectRole"];

export const projectsKey = (workspaceId: string | undefined) => ["projects", "list", workspaceId] as const;
export const projectKey = (projectId: string | undefined) => ["projects", "detail", projectId] as const;
export const projectMembersKey = (projectId: string | undefined) => ["projects", "members", projectId] as const;
export const projectMeetingsKey = (projectId: string | undefined) => ["meetings", "list", "project", projectId] as const;

// Only the projects the caller can see: the server leaves the others out, so the app never has to filter.
export function useProjects(workspaceId: string | undefined) {
  return useQuery({
    queryKey: projectsKey(workspaceId),
    enabled: Boolean(workspaceId),
    queryFn: async () =>
      unwrap(await api.GET("/workspaces/{workspace_id}/projects", { params: { path: { workspace_id: workspaceId ?? "" } } })),
  });
}

export function useProject(projectId: string | undefined) {
  return useQuery({
    queryKey: projectKey(projectId),
    enabled: Boolean(projectId),
    queryFn: async () => unwrap(await api.GET("/projects/{project_id}", { params: { path: { project_id: projectId ?? "" } } })),
  });
}

export function useProjectMeetings(projectId: string | undefined) {
  return useQuery({
    queryKey: projectMeetingsKey(projectId),
    enabled: Boolean(projectId),
    queryFn: async () =>
      unwrap(await api.GET("/projects/{project_id}/meetings", { params: { path: { project_id: projectId ?? "" } } })),
    refetchInterval: 10_000,
  });
}

export function useProjectMembers(projectId: string | undefined) {
  return useQuery({
    queryKey: projectMembersKey(projectId),
    enabled: Boolean(projectId),
    queryFn: async () =>
      unwrap(await api.GET("/projects/{project_id}/members", { params: { path: { project_id: projectId ?? "" } } })),
  });
}

export function useCreateProject(workspaceId: string | undefined) {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: async (body: { name: string; description?: string | null; lead_user_id?: string | null; member_user_ids: string[] }) =>
      unwrap(await api.POST("/workspaces/{workspace_id}/projects", { params: { path: { workspace_id: workspaceId ?? "" } }, body })),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["projects"] }),
  });
}

export function useCreateProjectMeeting(projectId: string | undefined) {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: async (body: { title: string; attendee_user_ids: string[]; guest_names: string[] }) =>
      unwrap(await api.POST("/projects/{project_id}/meetings", { params: { path: { project_id: projectId ?? "" } }, body })),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["projects"] });

      return queryClient.invalidateQueries({ queryKey: ["meetings", "list"] });
    },
  });
}

// Adding, changing and removing someone all change the member list and the counts on the project.
function useMemberChange<TInput>(projectId: string | undefined, run: (input: TInput) => Promise<unknown>) {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: run,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: projectMembersKey(projectId) });

      return queryClient.invalidateQueries({ queryKey: ["projects"] });
    },
  });
}

export function useAddProjectMember(projectId: string | undefined) {
  return useMemberChange(projectId, async (input: { userId: string; role: ProjectRole }) =>
    unwrap(
      await api.POST("/projects/{project_id}/members", {
        params: { path: { project_id: projectId ?? "" } },
        body: { user_id: input.userId, role: input.role },
      }),
    ),
  );
}

export function useChangeProjectRole(projectId: string | undefined) {
  return useMemberChange(projectId, async (input: { userId: string; role: ProjectRole }) =>
    unwrap(
      await api.PATCH("/projects/{project_id}/members/{user_id}", {
        params: { path: { project_id: projectId ?? "", user_id: input.userId } },
        body: { role: input.role },
      }),
    ),
  );
}

export function useRemoveProjectMember(projectId: string | undefined) {
  return useMemberChange(projectId, async (userId: string) =>
    unwrap(await api.DELETE("/projects/{project_id}/members/{user_id}", { params: { path: { project_id: projectId ?? "", user_id: userId } } })),
  );
}
