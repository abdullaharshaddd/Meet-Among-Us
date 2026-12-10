import { Platform } from "react-native";
import { FileSystemUploadType, uploadAsync } from "expo-file-system/legacy";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError, unwrap } from "./client";
import type { components } from "./types.gen";

export type EnrollmentLanguage = components["schemas"]["EnrollmentLanguage"];
export type EnrollmentStatus = components["schemas"]["EnrollmentStatus"];
export type EnrollmentStatusResponse = components["schemas"]["EnrollmentStatusResponse"];
export type PassageStatus = components["schemas"]["PassageStatus"];
export type UploadUrlResponse = components["schemas"]["UploadUrlResponse"];
export type SubmitSampleResponse = components["schemas"]["SubmitSampleResponse"];

// Phones record AAC in m4a; a browser records webm. Both are accepted by the
// backend, see ADR-0019.
const isWeb = Platform.OS === "web";
const uploadFormat = isWeb ? "webm" : "m4a";
const uploadContentType = isWeb ? "audio/webm" : "audio/mp4";

export const enrollmentStatusKey = ["enrollment", "status"] as const;

export function useEnrollmentStatus() {
  return useQuery({
    queryKey: enrollmentStatusKey,
    queryFn: async () => unwrap(await api.GET("/enrollment/status")),
  });
}

export function useRequestUploadUrl() {
  return useMutation({
    mutationFn: async (language: EnrollmentLanguage) =>
      unwrap(await api.POST("/enrollment/uploads", { body: { language, audio_format: uploadFormat } })),
  });
}

type UploadRecordingInput = {
  uploadUrl: string;
  fileUri: string;
};

type PutResult = { status: number; body: string };

const PUT_ATTEMPTS = 3;
const PUT_BACKOFF_MS = 1000;

// Native uploadAsync sends the file bytes with exactly the Content-Type we give it. React Native's fetch
// rewrites the Content-Type of a Blob body, which breaks the signature (R2: SignatureDoesNotMatch).
// Web has no uploadAsync, and a browser's fetch keeps the header we set.
async function putFile(uploadUrl: string, fileUri: string): Promise<PutResult> {
  if (isWeb) {
    const blob = await (await fetch(fileUri)).blob();
    const response = await fetch(uploadUrl, { method: "PUT", headers: { "Content-Type": uploadContentType }, body: blob });
    return { status: response.status, body: await response.text() };
  }

  return uploadAsync(uploadUrl, fileUri, {
    httpMethod: "PUT",
    uploadType: FileSystemUploadType.BINARY_CONTENT,
    headers: { "Content-Type": uploadContentType },
  });
}

// R2 explains a refusal in an XML body; keep its code and message so a failure names its cause.
function describeRejection({ status, body }: PutResult) {
  const code = /<Code>(.*?)<\/Code>/.exec(body)?.[1];
  const message = /<Message>(.*?)<\/Message>/.exec(body)?.[1];
  const reason = code ? `${code}${message ? `: ${message}` : ""}` : body.trim().slice(0, 200);

  return `Storage rejected the file — ${status}${reason ? ` ${reason}` : ""}`;
}

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

// Retries only what can pass on its own: a network throw or a 5xx. A 4xx (bad signature, expired URL)
// gives the same answer every time, so it fails straight away with R2's explanation.
async function putWithRetry(uploadUrl: string, fileUri: string) {
  for (let attempt = 1; ; attempt += 1) {
    let rejection: string | null = null;

    try {
      const result = await putFile(uploadUrl, fileUri);

      if (result.status >= 200 && result.status < 300) return;

      rejection = describeRejection(result);

      if (result.status < 500) throw new ApiError(result.status, { detail: rejection });
    } catch (error) {
      if (error instanceof ApiError) throw error;

      rejection = null;
    }

    if (attempt === PUT_ATTEMPTS) {
      throw new ApiError(rejection ? 502 : 0, { detail: rejection ?? "Couldn't reach storage" });
    }

    await sleep(PUT_BACKOFF_MS * 2 ** (attempt - 1));
  }
}

// Not the `api` client: the presigned URL points at R2, not our backend, and R2 rejects requests
// that carry our Authorization header.
export function useUploadRecording() {
  return useMutation({
    mutationFn: ({ uploadUrl, fileUri }: UploadRecordingInput) => putWithRetry(uploadUrl, fileUri),
  });
}

type SubmitSampleInput = {
  language: EnrollmentLanguage;
  audioKey: string;
};

export function useSubmitSample() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: async ({ language, audioKey }: SubmitSampleInput) =>
      unwrap(await api.POST("/enrollment/samples", { body: { language, audio_key: audioKey } })),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: enrollmentStatusKey }),
  });
}

export function useResetEnrollment() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: async () => unwrap(await api.DELETE("/enrollment")),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: enrollmentStatusKey }),
  });
}
