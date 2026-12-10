# Glossary

Plain-English definitions, added the first time each term is used in code.

- **Connection pooler** — a proxy that sits in front of Postgres and hands out a small set of
  real database connections to many client requests, so the database itself doesn't have to
  open a connection per request.
- **Transaction pooling mode** — a pooler mode that hands out a database connection only for
  the length of one transaction, then takes it back — cheaper, but the connection you get can
  change between transactions.
- **Migration** — a versioned, scripted change to the database schema (e.g. "add this table"),
  so every environment ends up with the same schema by applying the same scripts in order.
- **Design token** — a named constant (a color, font, spacing value) used instead of a
  hardcoded literal, so the whole app can be restyled by editing one file.
- **Google ID token** — a signed JWT from Google that proves who a user is (their Google
  account, email, name) — different from a Google *access* token, which grants permission to
  call a Google API on the user's behalf. Sign-in only needs the ID token.
- **JWT access/refresh token pair** — a short-lived access token (sent with every request,
  ~15 min) and a long-lived refresh token (~30 days, used only to get a new access token).
  Splitting them means a leaked access token expires fast, while the user doesn't have to
  log in again constantly.
- **RMS level** — a rolling average of how loud an audio signal is over a short window, the
  standard way to turn a raw waveform into the single "how loud right now" number a level
  meter displays.
- **Clipping** — when an audio signal is louder than a microphone or file format can represent,
  so its peaks get flattened off instead of recorded accurately — permanent, unrecoverable
  distortion, not something you can fix after the fact.
- **Peak hold** — a level meter convention where the loudest recent point stays marked (and
  slowly decays) after the sound itself has quieted down, so a glance shows recent headroom,
  not just the current instant.
- **Ring buffer** — a fixed-size array that wraps around: writing past the last slot continues
  at slot zero. Lets you keep a rolling window of recent history without ever resizing or
  shifting an array.
- **RTL (right-to-left)** — a script, like Urdu or Arabic, that reads and lays text out from
  right to left instead of left to right.
- **Bidirectional isolate** — a pair of invisible Unicode characters placed around a run of
  text in one direction (e.g. Urdu) to stop it from disturbing the layout of surrounding text
  going the other direction (e.g. English) when the two are mixed in one sentence.
- **Type scale** — a fixed, named set of font sizes and line-heights (e.g. "heading", "body",
  "caption") that every screen picks from, instead of choosing arbitrary numbers per screen.
- **Elevation** — how "raised" a surface looks relative to the screen behind it (e.g. a card vs.
  a modal on top of it), signalled here by background color and border rather than a drop shadow.
- **Reduced motion** — an OS-level accessibility setting a user turns on to minimize animation;
  respecting apps switch springs/transitions for instant state changes when it's on.
- **Keystore** — a file holding the cryptographic key an Android app is signed with. Google
  Sign-In (and the Play Store later) identify *which* build of an app is asking by the
  certificate in its keystore, not just its package name.
- **SHA-1 fingerprint** — a short hash of the certificate inside a keystore. Google Cloud
  Console uses it to recognize "this specific signed build is really MeetAmongUs," which is why
  a new keystore (e.g. a new EAS build profile) needs its fingerprint registered again.
- **Salt** — a random value mixed into a password before hashing, unique per user, so two
  people with the same password get different stored hashes and an attacker can't precompute
  one lookup table that cracks every account at once.
- **Key derivation function (KDF)** — a hash function deliberately made slow and memory-hungry
  (like scrypt), so that guessing millions of passwords against a stolen hash takes
  impractically long, unlike a fast general-purpose hash like SHA-256.
- **Timing-safe comparison** — comparing two secrets byte-by-byte in constant time regardless of
  where they first differ, so an attacker can't use response-time differences to guess a secret
  one byte at a time.
- **`jti`** — "JWT ID," a standard JWT claim holding a unique identifier for that one token.
  Used here to look up the token's row in the database, since the token itself can't be revoked
  once issued but the database row backing it can be marked used.
- **Refresh token rotation** — issuing a brand-new refresh token every time the old one is
  redeemed, and invalidating the old one, so a single refresh token is only ever usable once.
- **Token family** — every refresh token produced by rotating from one original login, linked so
  that if an already-used one is ever presented again (a sign it was stolen and replayed), the
  whole chain can be shut down at once instead of just the one token.
- **Sliding window (rate limiting)** — counting only the requests from the last N seconds
  (dropping older ones as time passes) rather than resetting a count at fixed clock intervals,
  so the limit applies evenly no matter when in a minute a burst happens to land.
- **UI thread vs. JS thread** — React Native runs app logic (state, re-renders) on one thread and
  actual on-screen drawing on another. Animation code that only touches the UI thread (as
  Reanimated's `useFrameCallback`/`useAnimatedStyle` do) keeps running smoothly even if the JS
  thread is busy or the component isn't re-rendering at all.
- **VAD (voice activity detection)** — automatically finding which stretches of an audio clip
  are someone speaking, as opposed to silence or background noise.
- **Speaker embedding** — a fixed-length list of numbers a neural network produces from a
  speech clip, positioned so that clips from the same person land close together and clips
  from different people land far apart.
- **ECAPA-TDNN** — the neural network (and, here, the specific pretrained model) used to
  produce speaker embeddings — trained on VoxCeleb, a large but overwhelmingly English dataset.
- **Cosine similarity** — how alike two vectors' directions are, ignoring their length: 1.0
  means pointing the same way, 0 means unrelated, -1.0 means opposite. Used here to compare
  speaker embeddings.
- **L2 normalisation** — rescaling a vector so its length becomes exactly 1, leaving only its
  direction. Done to embeddings before averaging or comparing them, since only direction is
  meant to carry speaker identity, not magnitude.
- **Centroid** — the average position of a set of points — here, the average of a user's three
  enrollment-passage embeddings, used as their one reference voiceprint.
- **SNR (signal-to-noise ratio)** — how much louder the wanted signal (speech) is than the
  unwanted background noise, in decibels. Higher means cleaner audio.
- **Equal error rate (EER)** — a single number summarizing a verification system's accuracy:
  the error rate at the one threshold where wrongly accepting an impostor and wrongly
  rejecting the real person happen equally often. Lower is better.
- **Secure context** — a browser security requirement that microphone/camera access (and a
  few other sensitive APIs) only works on pages loaded over HTTPS, or from `localhost`. A page
  loaded over plain HTTP from a LAN IP (e.g. `http://192.168.1.5:8001`) does not qualify, even
  on a private network — this is why the dev enrollment harness needs a self-signed TLS
  certificate to be usable from a phone. See docs/adr/0015-dev-enrollment-harness.md.
- **Crockford Base32** — a 32-symbol alphabet (digits 0-9 and letters A-Z, minus I, L, O, U)
  designed to be read aloud and typed back correctly: the dropped letters are the ones most
  often confused with a digit or with each other. Used here for workspace join codes.
- **SMTP / app password** — SMTP is the protocol used to hand an email to a mail server for
  delivery. An app password is a separate, revocable password Google issues for exactly this —
  letting a script send through a Gmail account without using (or storing) the account's real
  login password.
- **Background task** — work scheduled to run after an HTTP response is already on its way to
  the client, so the request doesn't wait on something slow (like sending an email) that the
  response doesn't actually need to succeed.
- **Idempotent** — an operation that produces the same end state no matter how many times it's
  repeated with the same input. An idempotent "accept invite" means clicking the link twice
  doesn't error or double-join the workspace.
- **Deep link** — a URL that opens directly to a specific screen inside an app (rather than the
  app's home screen) when the app is installed, e.g. tapping an invite link opens the join
  screen instead of a browser.
- **AAC / m4a** — a compressed audio format (AAC) stored in an MP4-style file (.m4a); it is what Expo records on Android.
- **ffmpeg** — a command-line program that converts almost any audio or video file into another format; the ML service uses it to read m4a.
- **Workspace** — a group of people (a team or company) who share projects and meetings in the app.
- **Join code** — an 8-character code (shown as XXXX-XXXX) that lets anyone who has it join a workspace without an email invite.
- **Unknown Speaker N** — a label for a stretch of speech whose voice did not match anyone enrolled in the workspace; the same unmatched voice keeps the same number within one clip. It is not a person, and it is different from a Guest.
- **Guest** — a real, named outside person the host invites to one meeting; they have no account or voiceprint.
- **Speech segment** — one continuous stretch of speech cut out of a recording, with its own start time, end time and speaker embedding.
- **Match threshold** — the minimum cosine similarity at which a voice counts as belonging to an enrolled person; below it the voice is Unknown.
- **Score floor** — the least similarity a voice must reach before we put a name on it; it rises with how much speech we heard, because short clips score low even for the right person.
- **Margin** — how far the best match's score is ahead of the second-best; a small margin means two people sound alike to us, so we say Unknown instead of guessing.
- **Pooling** — averaging the embeddings of neighbouring pieces of speech that seem to be the same person, so one weak piece cannot change the decision.
- **Easing curve** — the shape of how fast an animation moves over its length; "ease-out" starts quick and slows gently at the end, which feels natural for things that settle into place.
- **Spring animation** — an animation that moves like a weight on a spring instead of following a fixed timing, so it can overshoot slightly and settle.
- **Scrim** — the semi-transparent dark layer drawn over a screen behind a sheet, so the sheet stands out and the content underneath is clearly out of reach.
- **Light/dark palette** — one full set of color tokens for each theme, with identical names, so a component asks for "surface" and gets the right shade for whichever theme is on.
- **Unclear** — a label for a short stretch of speech that matched nobody and is too brief to tell whether it is a new voice, so it is not given an Unknown Speaker number.
- **Signal colour** — the one bright orange in the app, kept for "recording or live right now", so seeing it always means the microphone is active.
- **Hairline** — the thinnest line a screen can draw, one physical pixel wide, used for borders and dividers instead of heavy boxes.
- **Tabular figures** — digits that all take the same width, so a ticking timer doesn't jiggle left and right as the numbers change.
- **Speaker hue** — one of six small colours used on a dot or bar to tell speakers apart at a glance; it is never used for text.
- **Word-level timestamps** — for every word in a transcript, the second it started and the second it ended, which is what lets us say which speaker's turn each word fell into.
- **Diarization** — working out who spoke when in a recording; we do this ourselves from enrolled voiceprints rather than letting the transcription engine do it.
- **Code-switching** — mixing two languages in one sentence, such as Urdu with English work words, the way many Pakistani professionals talk.
- **WER (word error rate)** — the share of words a transcript gets wrong compared with a hand-written reference (substituted, missed or extra words); lower is better.
- **CER (character error rate)** — the same measure counted in characters instead of words, which suits Urdu because where one word ends and the next begins is written inconsistently.
- **Bidi isolate** — an invisible character pair that seals a stretch of text so the left-to-right or right-to-left order of its neighbours can't rearrange it; used so "15:00" stays in order inside an Urdu sentence.
- **Control border** — the outline of something you can press or tick, held to a stricter contrast than ordinary dividers so you can always see where the control is.
- **Dock** — the row of buttons that floats a fixed distance above the bottom of a screen (or above the tab bar), with the list fading out underneath it.
- **Bottom sheet** — a panel that slides up from the bottom of the screen over a dimmed background and can be dragged down to close.
- **Hold to confirm** — a button that only acts after being pressed for a set time, shown by a ring filling up, used for things that cannot be undone like ending a meeting.
- **Citation chip** — a small tag on an assistant answer that names the meeting and moment the answer came from, and jumps there when tapped.
- **LLM (large language model)** — a program trained on a huge amount of text that writes a reply to whatever text you give it; here it reads a transcript and writes the summary.
- **Prompted baseline** — the result you get from an LLM using only written instructions, with no extra training; it is the score a trained model has to beat.
- **Groundedness** — whether every statement in a summary is actually backed by the words in the transcript it points to.
- **Turn citation** — the number of a transcript line attached to a claim, so you can open that line and check the claim.
- **JSON mode** — a setting that makes the LLM reply in a strict, machine-readable format instead of free-form prose.
- **Tokens per minute (TPM)** — the cap on how much text a free API account may send and receive each minute, counted in small pieces of words called tokens.
- **ROUGE** — a score for how many words and short word-runs a written summary shares with a human-written one.
- **BERTScore** — a score for how close in meaning a written summary is to a human-written one, judged by a language model instead of by exact words.
- **Invite token** — a long random string in the emailed invite; whoever holds it and is signed in can accept that one invite.
- **Row lock** — a database promise that only one request at a time may change a given row, used so two people cannot accept the same invite at once.
- **Devanagari** — the script Hindi is written in; Whisper sometimes writes Urdu speech in it by mistake, so we flag it and ask again as Urdu.
- **Roman Urdu** — Urdu written in English letters, like "yaar deadline bohat qareeb hai"; we count it as English text because only the letters are looked at.
- **Whisper** — the open speech-to-text model (Groq runs it for us) that turns audio into words with the second each one was said.
- **Participant list** — the people who were actually in a meeting; only they are considered when naming who is speaking.
- **Quote check** — after the summarizer answers, we confirm that each decision's and action item's quote really appears in the transcript lines it points to.
- **Dropped item** — a decision or action item we removed because its quote was not in the lines it cited; the result reports how many were dropped.
- **Channel mismatch** — comparing a voice recorded one way (a browser on a laptop) with one recorded another way (a phone); the match score drops even for the same person.
- **Attendee** — one person listed on one meeting: a workspace member, a named guest, or a former member.
- **Consent record** — one attendee's saved answer to "may this meeting be recorded", with the wording they saw.
- **Meeting status** — where a meeting is: waiting for audio, processing, done, or failed.
- **Failed step** — which of the three processing steps (align, transcript or summary) stopped, so a retry only redoes what is missing.
- **Split-then-merge** — summarizing a long transcript in parts and joining the results, with the line numbers kept so every citation still points at the right line.
- **Speaker rename** — telling the app that "Unknown Speaker 2" is really a named attendee or guest; it changes how that voice is shown in the meeting and nothing else.
- **Former member** — what a deleted account's name becomes in meetings that stay.
- **Anonymise** — replace a person's name with a neutral label while keeping the record itself.
- **Re-authentication** — asking for the password again (or a fresh Google sign-in) before something that cannot be undone.
- **Chunk** — one 30-second piece of a phone's recording, saved as its own file so a crash loses at most the part not yet cut.
- **ADTS** — a way of writing AAC audio where every small frame carries its own header, so the file can be read while it is still being written and survives a crash.
- **AAC** — a common compressed audio format that Android phones can record directly.
- **Frame (audio)** — the smallest piece of an AAC file, about 64 milliseconds of sound here; chunks are cut between frames.
- **Upload queue** — a saved list of chunks still to send, kept on the phone so it keeps trying after the app is closed and reopened.
- **Foreground service** — an Android feature that keeps an app's recording alive with a visible notification while the screen is off.
- **Sync beacon** — a known sound played by the host's phone at the start and end of a meeting so every phone's recording can be lined up in time.
- **Chirp** — the beacon sound: a tone that slides smoothly from a low pitch to a higher one over three seconds.
- **Matched filter** — sliding a copy of the known chirp along a recording and finding where the two line up best, which gives the exact moment the chirp was heard.
- **Beacon device** — the host's phone, the one that plays the chirp.
- **Lobby** — the waiting state after the host starts a meeting and before recording begins, where attendees join.
- **Skipped participant** — a joined person the host gave up waiting for because their phone never finished uploading.

- **Project** — a group of meetings inside a workspace, with its own list of members; people who are not in it cannot see it.
- **Project lead** — a project member who can add and remove the other members of that project.
- **Composite foreign key** — a link between tables that matches on two columns together, so the database itself refuses rows that point at the wrong workspace.
- **Reference track** — the one phone recording that gets transcribed (the one with the most speech energy); every other phone's recording is lined up against it.
- **Clock drift** — how much faster or slower one phone's clock runs than another's, in parts per million; two chirps far apart in time are needed to see it.
- **Align step** — the first processing step: find the chirp in each phone's recording, pick the reference track and save how far each recording is shifted from it.
- **Speech energy** — how loud the speech parts of a recording are, used to pick the phone that heard the room best.
- **Cross-correlation** — sliding one recording along another and measuring how alike they are at each shift; the shift where they match best is how far apart the two phones' clocks are.
- **Shortfall (phone)** — on average, how many decibels quieter a phone was than the best phone over every moment anyone spoke; the phone with the smallest shortfall heard everybody best and becomes the reference track.
- **Transliteration** — writing the same words in a different alphabet without translating or correcting them, such as Urdu script into Roman Urdu.
