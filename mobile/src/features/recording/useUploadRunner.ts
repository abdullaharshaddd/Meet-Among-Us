import { useCallback, useEffect, useRef, useState } from "react";
import { useNetInfo } from "@react-native-community/netinfo";
import { File } from "expo-file-system";
import { FileSystemUploadType, uploadAsync } from "expo-file-system/legacy";
import { ApiError } from "@/api/client";
import { confirmChunk, finishUpload, requestChunkUpload } from "@/api/recording";
import { listChunks, markPending, markUploaded, type QueuedChunk } from "./uploadQueue";

export type UploadPhase = "idle" | "uploading" | "offline" | "waiting_to_retry" | "done";

const CHUNK_CONTENT_TYPE = "audio/aac";
const FIRST_RETRY_SECONDS = 4;
const LONGEST_RETRY_SECONDS = 30;

const sleep = (milliseconds: number) => new Promise<void>((resolve) => setTimeout(resolve, milliseconds));

// uploadAsync streams the file with native HTTP and sends exactly the Content-Type we give it. React Native's
// fetch rewrites the Content-Type of a Blob body, which broke the signature (R2: SignatureDoesNotMatch).
// The backend signs only content-type and host, so that single header is all the phone has to match.
async function putChunkFile(uploadUrl: string, fileUri: string) {
  const response = await uploadAsync(uploadUrl, fileUri, {
    httpMethod: "PUT",
    uploadType: FileSystemUploadType.BINARY_CONTENT,
    headers: { "Content-Type": CHUNK_CONTENT_TYPE },
  });

  if (response.status >= 200 && response.status < 300) return;

  // R2 explains a refusal in an XML body. The code goes to the log for us; users get a plain sentence.
  const code = /<Code>(.*?)<\/Code>/.exec(response.body)?.[1] ?? "unknown";
  const message = /<Message>(.*?)<\/Message>/.exec(response.body)?.[1] ?? "";

  console.warn(`[upload] storage refused the PUT: status=${response.status} code=${code} message="${message}" sentContentType=${CHUNK_CONTENT_TYPE}`);

  throw new Error("Storage did not accept the recording");
}

// Sends every chunk that is not yet stored, then tells the server how many there are. Gives up on nothing:
// when something fails it waits and tries again, and keeps going after the app is reopened because the list
// of chunks lives in the database.
export function useUploadRunner(meetingId: string, enabled: boolean) {
  const { isConnected } = useNetInfo();
  const isOffline = isConnected === false;

  const [chunks, setChunks] = useState<QueuedChunk[]>([]);
  const [phase, setPhase] = useState<UploadPhase>("idle");
  const [currentSequence, setCurrentSequence] = useState<number | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [retryCount, setRetryCount] = useState(0);
  const isMounted = useRef(true);

  useEffect(() => {
    isMounted.current = true;

    return () => {
      isMounted.current = false;
    };
  }, []);

  const refreshChunks = useCallback(async () => {
    const latest = await listChunks(meetingId);

    if (isMounted.current) setChunks(latest);

    return latest;
  }, [meetingId]);

  useEffect(() => {
    void refreshChunks();
  }, [refreshChunks]);

  useEffect(() => {
    if (!enabled) return;

    if (isOffline) {
      setPhase("offline");
      return;
    }

    let isCancelled = false;

    const uploadEverything = async () => {
      let all = await refreshChunks();

      for (const chunk of all.filter((item) => !item.isUploaded)) {
        if (isCancelled) return false;

        setCurrentSequence(chunk.sequence);
        const ticket = await requestChunkUpload(meetingId, { ...chunk, recordedStartedAt: chunk.recordedStartedAt });

        if (!ticket.already_uploaded && ticket.upload_url) await putChunkFile(ticket.upload_url, chunk.fileUri);

        await confirmChunk(meetingId, chunk.sequence);
        await markUploaded(meetingId, chunk.sequence);
        await refreshChunks();
      }

      all = await listChunks(meetingId);

      try {
        await finishUpload(meetingId, all.length);
      } catch (error) {
        // The server is missing some chunks, so they go up again on the next round.
        const missing = error instanceof ApiError && typeof error.body === "object" && error.body ? (error.body as { missing?: number[] }).missing : undefined;

        if (missing) {
          await markPending(meetingId, missing);
          await refreshChunks();
        }

        throw error;
      }

      for (const chunk of all) {
        try {
          new File(chunk.fileUri).delete();
        } catch {
          // A file that is already gone costs nothing.
        }
      }

      return true;
    };

    const run = async () => {
      let waitSeconds = FIRST_RETRY_SECONDS;

      while (!isCancelled) {
        setPhase("uploading");
        setErrorMessage(null);

        try {
          if (await uploadEverything()) {
            if (!isCancelled) {
              setPhase("done");
              setCurrentSequence(null);
            }

            return;
          }
        } catch (error) {
          if (isCancelled) return;

          setErrorMessage(error instanceof Error ? error.message : "The upload failed.");
          setPhase("waiting_to_retry");
          await sleep(waitSeconds * 1000);
          waitSeconds = Math.min(waitSeconds * 2, LONGEST_RETRY_SECONDS);
        }
      }
    };

    void run();

    return () => {
      isCancelled = true;
    };
  }, [enabled, isOffline, meetingId, retryCount, refreshChunks]);

  const retryNow = () => setRetryCount((count) => count + 1);

  const uploadedCount = chunks.filter((chunk) => chunk.isUploaded).length;

  return { chunks, uploadedCount, totalCount: chunks.length, phase, currentSequence, errorMessage, retryNow };
}
