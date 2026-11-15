import { createAudioPlayer } from "expo-audio";

const chirpAsset = require("../../../assets/audio/sync-chirp.wav");

// Same length as the file made by scripts/generate_sync_chirp.py.
export const CHIRP_SECONDS = 3;

// Plays the sync chirp out of the phone speaker. The recorder is already running, so it hears it too.
export function playChirp() {
  const player = createAudioPlayer(chirpAsset);

  player.volume = 1;
  player.addListener("playbackStatusUpdate", (status) => {
    if (status.didJustFinish) player.remove();
  });
  player.play();
}
