# Keys Copilot MIDI

Map physical piano keys to a screen or XR overlay. Route the same performance to a named Ableton Live track, a software instrument or a hardware sound module. The local monitor and optional Model Context Protocol (MCP) server share one MIDI input.

## Windows portable app

1. [Download the Windows x64 ZIP](https://github.com/OrchidRLan/keys-copilot-midi/releases/download/v0.4.0/Keys-Copilot-MIDI-0.4.0-Windows-x64.zip). Extract the entire folder to a writable location and open **Keys Copilot MIDI.exe**. Python is bundled.
2. Connect a MIDI keyboard. One input is selected automatically. With several ports, choose the one carrying notes. **Learn range** uses the lowest and highest keys you play to fit the display.
3. Click **Browse sounds** and search for `flute`. Select a row and click **Preview** or double-click the row. **Use sound** saves the selected instrument and route. For manual routing, use **Save & play** in the main window. Press **Esc** to stop notes.

## Quest sound wheel

In a [compatible XR host](https://github.com/OrchidRLan/keys-copilot-midi/tree/main/quest), **hold a track's instrument icon**. Move left or right for a sound and up or down for a source. Pause to audition, then release to select. Tap the icon to search. Windows and GO:KEYS selections are for solo playback. A supported Live selection changes the instrument on the existing track. Save the Set in Live to keep that change.

Version 0.4 includes the Windows sound worker, a local Python adapter, and Unity wheel source. The host app, its scenes and Quest APK are separate. For Live, rerun **Live setup** once to update the control surface and restart Live. Close the desktop monitor before starting the XR bridge.

## Browse sounds

Filter by source or search across names, families, track names, plug-ins and Roland codes. The app lists installed sounds separately from hardware catalogs and saved files. A listed sound needs the matching source for playback.

| Sound source | What to set up |
| --- | --- |
| Windows instruments | On the Microsoft GS synth, browse 128 General MIDI programs in 16 families. Quick picks shows 8 of these programs. |
| Roland GO:KEYS 3 / 5 | Choose the USB MIDI output for your keyboard. Confirm the model if Windows shows a generic name. |
| Keyboard speakers / monitor only | Use the keyboard's built-in sounds. The app sends no MIDI back. Controllers without speakers or sounds need another source to be heard. |
| Ableton Live | Supply a virtual MIDI port. Enable Track for its input in Live, select the matching port and channel on an instrument track, then set Monitor to In. |
| MIDI output / sound module | Select a port and channel. Keep the existing patch or select a program from 0 to 127. |

**What gets scanned?** The header counts [Windows MIDI input and output ports](https://learn.microsoft.com/en-us/windows/win32/multimedia/querying-midi-devices) at launch and about every 1.8 seconds. There is no in-app port limit. A keyboard can expose multiple ports, and software can add virtual ones. Pick the performance port if your keyboard also exposes a DAW control port. One input and at most one output are active at a time.

### Ableton Live 12

1. In **Browse sounds → Live setup**, select your Live User Library folder. The app adds its own control surface under `Remote Scripts/KeysCopilotSounds`. An existing AbletonMCP or Keys bridge connection can scan in read-only mode without this step.
2. Restart Live. In **Settings → Tempo & MIDI** (or **Link, Tempo & MIDI**), select **KeysCopilotSounds** in an empty **Control Surface** slot. Keep both Input and Output at **None**. [Ableton setup guide](https://help.ableton.com/hc/en-us/articles/209072009-Installing-third-party-remote-scripts)
3. Click **Refresh**. Future launches scan automatically. Search while results arrive. Refresh after changing Sets. **Open .als** reads saved instrument names locally, even with Live closed. Offline rows are for reference only.

| In the list | What happens |
| --- | --- |
| Live Set | **Show track** locates the existing track. For **Preview** and **Save route**, match the track's [virtual MIDI bus](https://help.ableton.com/hc/en-us/articles/209774225-Setting-up-a-virtual-MIDI-bus) and channel. Preview sends a single note to that route. Other tracks listening to the same route may also sound. |
| Sounds, Instruments and Plugins | **Preview** requests Live's own browser audio when available. **Add track** asks before loading the selected item onto a new MIDI track. Save your Set in Live to keep it. |
| Plug-in presets | Only names [exposed by loaded plug-ins](https://docs.cycling74.com/apiref/lom/plugindevice/) are available. A unique matching instrument is required to load a preset on a new track. Some plug-ins manage presets internally. |

Live can list the same instrument in multiple folders. The Plugins list can include effects. Scans cover top-level MIDI instruments, browser items and exposed presets, with time and size limits. **Partial scan** means the list is incomplete. Try Refresh after Live finishes indexing. Scanning never loads a plug-in or changes your tracks.

The optional script uses local port 9878 and a per-install pairing file. Keep `pairing.key` private. To remove it, set its Control Surface slot to None, close Live and remove only the KeysCopilotSounds folder. The last User Library path is in `%LOCALAPPDATA%/KeysCopilotMIDI/user-library.txt`.

### Roland GO:KEYS 3 and 5

The first browser visit or detected Roland output retrieves the [official tone list](https://static.roland.com/assets/media/pdf/GOKEYS_ToneList_multi01_W.pdf). The app verifies the document and caches the names and program numbers in `go-keys-tones.local.json` beside the EXE. Six starter entries are available before download. The factory catalog contains 1,154 names. Six entries share conflicting addresses and are disabled. The app cannot read custom sounds from the keyboard.

**Preview** changes the hardware tone, plays a short C4 and restores the app's previous route. A tone set manually on the keyboard may remain changed. **Use sound** saves the bank and program. GO:KEYS [receives on channel 4](https://support.roland.com/hc/en-us/articles/23556989696411-GO-KEYS-5-GO-KEYS-3-Can-I-use-the-keyboard-as-a-MIDI-sound-module-with-a-DAW). Use one sound at a time and turn off Local Control if you hear doubled notes. The audio comes from the keyboard.

### Settings and development

The next launch reads `Keys Copilot.local.json` beside the EXE and waits for disconnected devices. Close the app and remove that file to reset. Keep it private when sharing the folder. MIDI drivers, virtual ports, Live and XR software are separate. Compatibility depends on the MIDI ports exposed by Windows.

**Developers** can use `Tools\keys-midi.exe` in place of `keys-midi` below. Close the app before reusing an exclusive port. The CLI uses its own profiles. To rebuild on Windows x64, use a fresh Python 3.13 environment with Tk, install `python -m pip install ".[mcp]" pyinstaller==6.22.3` and run `python windows/build.py` from this directory. The ZIP and SHA-256 file appear in `dist/`.

## Try the monitor from source

Use Python 3.11+ in a virtual environment. Python 3.12 is a good starting point if your platform lacks a prebuilt RtMidi wheel. Run from this directory.

```sh
python -m pip install ".[mcp]"
keys-midi ports
keys-midi monitor
```

Open [the monitor](http://127.0.0.1:8765/) and hold an on-screen key for a silent visual test. Stop the command with Ctrl+C. For a physical keyboard, run `keys-midi monitor --input "Your MIDI input"`. An exact port name or a unique substring works. No vendor name is hard-coded.

## Fit your keyboard

1. Turn off split, layer and transpose. Measure the playing area from the left edge of the first key to the right edge of the last, excluding the case.
2. Replace the example input and width below. Play the two outermost keys in ascending order within 30 seconds. The command creates a new local profile.
3. Run the check and play every key once, including black keys. Vary velocity and press and release sustain if available.

```sh
keys-midi learn --input "Your MIDI input" --width-mm 870 --save piano.local.json
keys-midi check --profile piano.local.json --seconds 90
keys-midi monitor --profile piano.local.json
```

The check reports missing releases, out-of-range notes, channels, velocity range and pedal activity locally. A successful sweep verifies note input only. Check the overlay and each sound route separately. Set the optional top-level `channel` to 1–16 to isolate one input channel.

**For XR developers** — `keys-midi layout --profile piano.local.json` prints JSON. Each key provides a MIDI number, name, black/white flag, center from the left edge, width and depth in millimetres. Divide by 1,000 for metres. Align the back edges of the keys to a common line. Tune `white_depth_mm`, `black_depth_mm` and `black_ratio` for mini keys or a different keybed. The layout assumes uniform white keys and centered black keys. Headset pose calibration stays in the XR app.

If the Keys Copilot PC bridge already owns the keyboard, use `keys-midi monitor --bridge 9000 --profile piano.local.json`. This subscribes to the bridge's local JSON event stream without opening a second keyboard connection. The bridge omits input channels, so use channel 1 or omit the channel filter. The monitor is also available as local JSON at [layout](http://127.0.0.1:8765/layout) and [state](http://127.0.0.1:8765/state).

## Map sound sources

Copy the `routes` object from [studio.json](examples/studio.json) into your learned profile. Replace example output names with **exact** names from `keys-midi ports`. Keep only the destinations you use.

| Destination | What to configure |
| --- | --- |
| Ableton Live | Create a virtual MIDI port. In Live, enable Track input for it. Load one instrument per MIDI track, choose that port under MIDI From, select a different input channel per track and set Monitor to In. [Live routing guide](https://www.ableton.com/en/manual/routing-and-i-o/) |
| Hardware keyboard or module | Choose its MIDI output port and receive channel. Use its MIDI implementation chart for optional bank and program numbers. A controller without a sound engine needs an external instrument. |
| Software synth | Choose the synth's MIDI input as the router's destination. Enable the same channel and load a patch, or specify a supported program. |

```sh
keys-midi monitor --profile piano.local.json --allow-output
```

Choose a source in the monitor and play a physical key. **Monitor only** stops forwarding. For a fixed route, use `--sound "Piano / Live"` instead of `--allow-output`. Switching releases notes on the old destination. Play again to hear the new route. After an input disconnect the app retries the input and returns to monitoring. Select a sound again after reconnecting.

- Live routes send notes to prepared tracks. They don't install instruments, load plug-ins or edit clips. Pipa and guzheng require your own sounds.
- Channels use **1–16**. Bank MSB, bank LSB and program use **0–127**. For a chart numbered 1–128, subtract one from the displayed program. The GM flute example uses 73 for [display number 74](https://data.yamaha.com/download/files/2092391#page=74). A manufacturer-specific patch may use different values.
- MIDI carries performance data. Listen through the selected instrument's audio output. Avoid duplicate direct monitoring, MIDI echo and loops through a virtual port. Use a dedicated destination channel for each route.
- The router forwards note presses, releases and binary sustain. It merges accepted input channels onto the selected output channel. Controller-specific SysEx, MPE expression and automatic patch discovery are outside this release.

## Use with an MCP client

Point the client's stdio configuration to the installed executable and an absolute profile path. The learned profile contains your input port.

```json
{
  "mcpServers": {
    "keys-copilot-midi": {
      "command": "keys-midi",
      "args": ["mcp", "--profile", "/absolute/path/piano.local.json", "--monitor-port", "8765"]
    }
  }
}
```

| Tool | Result |
| --- | --- |
| `list_midi_devices` | Local MIDI inputs and outputs |
| `keyboard_layout` | Key geometry for your display |
| `performance_state` | Held keys, durations, velocity, sustain and the last 12 releases |
| `sound_sources` | Configured routes and current selection |
| `select_sound` | Switch to a configured name or `monitor`, only with `--allow-output` |

Append `--allow-output` to the arguments to enable switching in MCP and the optional monitor. Try asking “Which keys am I holding?” or “Switch to Flute / Live.” The MCP process serves its own monitor, so stop any separate monitor using the same port. MCP reads snapshots. The MIDI callback handles live routing.

## Compatibility and tests

Designed for chromatic piano keyboards exposed as MIDI inputs by the host. USB, DIN adapters and wireless devices depend on their drivers. A MIDI port alone cannot establish the physical dimensions or available sounds.

The original Keys Copilot XR workflow used a Roland GO:KEYS 5. This standalone package still needs physical validation across models. Automated tests cover all 8,256 contiguous ranges in MIDI 0–127, simulated routing, bridge events, the local HTTP API and an MCP stdio client. These tests measure software behavior, not market coverage.

Run `python -m pip install pytest` and `python -m pytest -q` after installing the MCP extra. To contribute a hardware result, include the model, OS, connection, key count and check results. Report physical alignment and patch switching separately. Leave out serial numbers and local paths.

## License

[MIT](LICENSE) applies to this directory. This standalone implementation adapts the key geometry and bridge event conventions from Keys Copilot. The XRC project, music, plug-ins, samples and commercial software are distributed separately.
