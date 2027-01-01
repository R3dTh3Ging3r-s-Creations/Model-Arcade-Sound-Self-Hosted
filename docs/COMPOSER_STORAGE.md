# Storage and integration keys

## Storage for new instruments

Open **Studio administration → Library storage** as the Library manager. Choose the default folder or select a new name, set the budget and save. A second administrator tab must refresh before saving changes based on an older version. Refresh after any transfer finishes.

- An installation uses the chosen folder for new downloads. Existing recordings stay playable in their original location. Updates to the folder selection never copy, move or delete recordings.
- A private root can have 32 named subfolders under `locations/`. Names accept 1–40 letters, numbers, underscores and hyphens and must start with a letter or number. For a separate drive, mount a dedicated empty folder there **before** registering its name. Use the server account as owner and mode `0700`. Symbolic links are rejected. Keep the hidden `.sound-location` marker with the data. If the volume goes offline, restore the mount before continuing.
- The budget covers installed downloadable sample packs across all locations. It starts at 16 GiB on new installations and accepts 1 MiB to 1 TiB. Existing settings survive upgrades. A higher budget allocates no disk space. The effective disk reserve is the largest of 256 MiB, 2% of the disk capped at 12 GiB, and the selected reserve.
- The per-file WAV limit accepts 1–44 MiB, with a hard ceiling of 46,080,044 bytes. Format and duration checks still apply. This limit affects new imports. Already saved audio, generated takes, backups and optional operator-installed libraries are outside the sample pack budget.

The **Audio tools** card shows detected components, the catalog file, master recordings and registered sample folders. Detection alone cannot guarantee a working renderer. Print a short passage before starting a session. To move the whole installation, stop Sound and back up the catalog, masters, instrument root, mounted folders and configuration together. Preserve ownership and permissions and verify playback after restarting.

## Connect a client

Open **API keys & MCP**. Choose the smallest preset for the job and review its permissions. The Composer preset includes score editing and WAV downloads. Add Library permissions to keep mixes or import audio. Library manager also grants instrument management. Only a key belonging to the manager can use that grant, and only while **Allow MCP installs and removals** is enabled.

Give the key a name and expiration. Store the one-time secret in your client's secret manager as `STUDIO_API_KEY`. Enter the server origin, checkout and an existing private WAV folder in the configuration builder. The copied JSON omits the secret. Rotate a key to replace its secret or revoke access from the list.

1. Run `composer_status` with an empty object to check engines, storage, installation access and file limits without exposing server paths.
2. Use `instrument_search` with `{"query":"Iowa"}`. Check the license and size with `instrument_details`.
3. Try `instrument_preview` with `{"instrument":"iowa_cello","listen":true}` to receive audio in a compatible MCP client and save a stereo WAV.
4. Use `instrument_install` and poll `instrument_status` until installed. Reload the instrument list. Keep the same project ID and use its current revision for edits.

Storage policy and server paths stay in the browser with the manager. The MCP install grant covers reviewed downloads and removal of unused instruments. Any saved revision that uses a pack protects it from removal.
