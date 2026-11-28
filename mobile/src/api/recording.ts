import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, unwrap } from "./client";
import type { components } from "./types.gen";
import { meetingKey } from "./meetings";

export type Tracks = components["schemas"]["TracksResponse"];
export type Participant = components["schemas"]["ParticipantResponse"];
export type BeaconKind = components["schemas"]["BeaconKind"];

export const tracksKey = (meetingId: string) => ["meetings", "tracks", meetingId] as const;

// The lobby, recording and upload screens all read this one poll: who is here, and what the meeting is doing.
export function useTracks(meetingId: string | undefined, intervalMilliseconds = 2500) {
  return useQuery({
    queryKey: tracksKey(meetingId ?? ""),
    enabled: Boolean(meetingId),
    queryFn: async () => unwrap(await api.GET("/meetings/{meeting_id}/tracks", { params: { path: { meeting_id: meetingId ?? "" } } })),
    refetchInterval: intervalMilliseconds,
  });
}

// Every step that changes the meeting refreshes both the poll and the meeting detail.
function useRefreshAfter(meetingId: string) {
  const queryClient = useQueryClient();

  return () => {
    void queryClient.invalidateQueries({ queryKey: tracksKey(meetingId) });
    void queryClient.invalidateQueries({ queryKey: meetingKey(meetingId) });
    void queryClient.invalidateQueries({ queryKey: ["meetings", "list"] });
  };
}

export function useStartMeeting(meetingId: string) {
  const refresh = useRefreshAfter(meetingId);

  return useMutation({
    mutationFn: async () => unwrap(await api.POST("/meetings/{meeting_id}/start", { params: { path: { meeting_id: meetingId } } })),
    onSuccess: refresh,
  });
}

export function useJoinMeeting(meetingId: string) {
  const refresh = useRefreshAfter(meetingId);

  return useMutation({
    mutationFn: async (deviceLabel: string | null) =>
      unwrap(await api.POST("/meetings/{meeting_id}/join", { params: { path: { meeting_id: meetingId } }, body: { device_label: deviceLabel } })),
    onSuccess: refresh,
  });
}

export function useBeginRecording(meetingId: string) {
  const refresh = useRefreshAfter(meetingId);

  return useMutation({
    mutationFn: async () => unwrap(await api.POST("/meetings/{meeting_id}/begin-recording", { params: { path: { meeting_id: meetingId } } })),
    onSuccess: refresh,
  });
}

export function useEndMeeting(meetingId: string) {
  const refresh = useRefreshAfter(meetingId);

  return useMutation({
    mutationFn: async () => unwrap(await api.POST("/meetings/{meeting_id}/end", { params: { path: { meeting_id: meetingId } } })),
    onSuccess: refresh,
  });
}

export function useSkipParticipant(meetingId: string) {
  const refresh = useRefreshAfter(meetingId);

  return useMutation({
    mutationFn: async (attendeeId: string) =>
      unwrap(
        await api.POST("/meetings/{meeting_id}/attendees/{attendee_id}/skip-recording", {
          params: { path: { meeting_id: meetingId, attendee_id: attendeeId } },
        }),
      ),
    onSuccess: refresh,
  });
}

// The calls below are plain functions, not hooks, because the upload queue and the recorder run outside of any screen.

export async function reportRecordingStarted(meetingId: string) {
  return unwrap(
    await api.POST("/meetings/{meeting_id}/recording-started", {
      params: { path: { meeting_id: meetingId } },
      body: { started_at: new Date().toISOString() },
    }),
  );
}

export async function reportBeacon(meetingId: string, kind: BeaconKind) {
  return unwrap(
    await api.POST("/meetings/{meeting_id}/beacon", {
      params: { path: { meeting_id: meetingId } },
      body: { kind, played_at: new Date().toISOString() },
    }),
  );
}

export type ChunkDetails = { sequence: number; recordedStartedAt: string | null; durationSec: number; sizeBytes: number; sha256: string };

export async function requestChunkUpload(meetingId: string, chunk: ChunkDetails) {
  return unwrap(
    await api.POST("/meetings/{meeting_id}/chunks/upload-url", {
      params: { path: { meeting_id: meetingId } },
      body: {
        sequence: chunk.sequence,
        recorded_started_at: chunk.recordedStartedAt,
        duration_sec: chunk.durationSec,
        size_bytes: chunk.sizeBytes,
        sha256: chunk.sha256,
      },
    }),
  );
}

export async function confirmChunk(meetingId: string, sequence: number) {
  return unwrap(
    await api.POST("/meetings/{meeting_id}/chunks/{sequence}/confirm", { params: { path: { meeting_id: meetingId, sequence } } }),
  );
}

export async function finishUpload(meetingId: string, totalChunks: number) {
  return unwrap(
    await api.POST("/meetings/{meeting_id}/chunks/finish", {
      params: { path: { meeting_id: meetingId } },
      body: { total_chunks: totalChunks },
    }),
  );
}
