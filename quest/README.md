# Quest sound wheel

A controller-driven instrument browser for a compatible Unity and XRC score. The Windows worker runs under the PC bridge. The standalone desktop browser works without Unity.

## Use the wheel

| Action | Result |
| --- | --- |
| Tap the instrument icon | Search by name, instrument family or code. Submit an empty search to refresh. |
| Hold the trigger for 0.18 s | Open five reusable cards next to the track. |
| Slide sideways or tilt the stick | Scroll through tones. Hold the stick further to travel faster. |
| Slide up or down, or flick the stick vertically | Switch sources while keeping the previous position in each list. |
| Pause on a sound for 0.30 s | Request one preview. Moving on stops the old preview. |
| Release | Apply the highlighted available sound only when the selection changed. Loss of tracking or focus cancels. |

The host supplies its own quick picks. Windows GS and GO:KEYS play one track at a time. Their selections are scoped to a session, document and track. They do not change a Live instrument or an exported MIDI file. Full arrangements continue through Live. Hardware audio comes from the keyboard. Use the host's PC audio relay for Windows and Live previews in the headset.

## PC setup

1. Extract the [Windows ZIP](https://github.com/OrchidRLan/keys-copilot-midi/releases/download/v0.4.0/Keys-Copilot-MIDI-0.4.0-Windows-x64.zip). Open **Keys Copilot MIDI.exe** once. For generic Roland port names, select the GO:KEYS output and save your choice. Let the factory tone list download.
2. In **Browse sounds → Live setup**, choose your Ableton User Library. Restart Live. In **Settings → Tempo & MIDI**, choose **KeysCopilotSounds** as a Control Surface. Set both ports to **None**. Repeat setup when upgrading 0.3. An edited control surface is preserved.
3. Close the desktop app. Point your compatible local bridge's `--sound-tool` to the extracted `Tools\keys-midi.exe`. The host keeps its MIDI input. The worker opens only a temporary output. For a USB-connected headset, keep the bridge on loopback.
4. Open your song before browsing. Wait for the Live scan to finish and reopen the wheel. Refresh after switching Sets or changing the device chain. Quick picks remain available if the PC library is offline.

Stop transport and recording before changing an instrument. An eligible Live browser item loads on the named MIDI track. An exposed plug-in preset can be applied to its own track. Live must confirm the change. If it does not, inspect the track before retrying. Some browser items have preview audio only. Other plug-ins manage their own presets. Save the Live Set on the computer.

## Host integration

The host supplies the score, track and project identity, input bindings and USB transport. The files here contain the reusable integration code. No headset application or lab project is bundled.

- In the same Unity runtime assembly, include `SoundWheel.cs` and the two files under `Unity/`. Exclude `tests/`. Reference XRC Toolkit Core, UI Toolkit and Unity 6000.4. Enable Meta Quest system keyboard for tap-to-search.
- Construct `WheelInput` on the instrument button using the host's theme, icon resolver, tracked trigger reader, fallback sounds and callback delegates. In the frame loop call `Tick` with the icon's world point, panel rotation, signed controller displacement in UI pixels and thumbstick axes. Positive Y in displacement goes down. Stick Y goes up. Supply null displacement for pointer input. Protect the header from rebuild while `active`. Call `Cancel` on tracking or focus loss and `Dispose` on teardown.
- Send catalog requests through your bridge. Map each returned row to `WheelItem(id, source, name, hint, available, previewable)`. On preview, send the item ID. A null item means stop. Update the header after a successful apply response. Retain the original sound if the request fails.
- On the PC, copy `quest_link.py` next to the host bridge and use one `QuestLink` per session. Never accept executable paths from the headset. Restrict commands to the local connection. Resolve the exact current document and track in the host before applying. Supply clip notes and tempo from that document. Stop on disconnect and call `close()` when shutting down.

```python
from quest_link import QuestLink

link = QuestLink(r"Tools\keys-midi.exe")
try:
    matches = link.request({"op": "catalog", "track": "Melody", "query": "flute"})
    print(matches["items"])
finally:
    link.close()
```

The `quest` CLI uses newline-delimited JSON over standard input and output. It opens no listening network port.

| op | Inputs | Response |
| --- | --- | --- |
| catalog | track, optional query and refresh | items, busy, status |
| preview | track, id | name and source |
| stop | none | empty object |
| apply | track, id, host document | confirmed track, id, name and source |
| play | track, selected id, host document, notes and bpm | seconds and playback ID |
| status | track, playback ID as id, host document | playing and completed |
| clear | track, host document | empty object |

Run `python -m pytest tests` at the repository root and `./quest/tests/run.ps1` on Windows with the Unity compiler installed. These checks cover simulated playback, device loss, control-surface messages and wheel interaction. Headset ergonomics and physical hardware playback still require a device test.
