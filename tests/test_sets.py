import gzip

import pytest

from keys_midi import sets


def _write(tmp_path, data):
    path = tmp_path / "Demo.als"
    path.write_bytes(gzip.compress(data.encode()))
    return path


def _project(tmp_path, tracks):
    return _write(
        tmp_path, f"<Ableton><LiveSet><Tracks>{tracks}</Tracks></LiveSet></Ableton>"
    )


def _midi(devices, name="Keys"):
    return f"""<MidiTrack>
    <Name><EffectiveName Value="Default"/><UserName Value="{name}"/></Name>
    <DeviceChain><DeviceChain><Devices>{devices}</Devices></DeviceChain></DeviceChain>
    </MidiTrack>"""


def test_rack_layers_and_effects_are_not_separate_sounds(tmp_path):
    rack = r"""<MidiVelocity/>
    <InstrumentGroupDevice>
      <LastPresetRef><Value><FilePresetRef><FileRef>
        <Path Value="Sounds\Keys\Grand Piano.adg"/>
      </FileRef></FilePresetRef></Value></LastPresetRef>
      <Branches><InstrumentBranch><DeviceChain><Devices>
        <OriginalSimpler><UserName Value="Upper layer"/></OriginalSimpler>
        <OriginalSimpler><UserName Value="Lower layer"/></OriginalSimpler>
      </Devices></DeviceChain></InstrumentBranch></Branches>
    </InstrumentGroupDevice>
    <Reverb/>"""
    tracks = "<AudioTrack/><GroupTrack/>" + _midi("") + _midi(rack, "Melody")
    tracks += _midi("<Eq8/><Reverb/>")
    path = _project(tmp_path, tracks)
    before = path.read_bytes()
    assert sets.read_set(path) == [
        {
            "name": "Grand Piano",
            "track": "Melody",
            "device": "Instrument Rack",
            "index": 3,
        }
    ]
    assert path.read_bytes() == before


@pytest.mark.parametrize(
    "profile, label",
    [
        (
            '<VstPluginInfo><PlugName Value="Sample synth"/><NumAudioInputs Value="0"/></VstPluginInfo>',
            "Sample synth",
        ),
        (
            '<Vst3PluginInfo><Name Value="Strings"/><NumAudioInputs Value="0"/></Vst3PluginInfo>',
            "Strings",
        ),
    ],
)
def test_instrument_plugin_names(tmp_path, profile, label):
    plugin = f"""<PluginDevice><PluginDesc>{profile}</PluginDesc>
        <UserName Value="Soft keys"/></PluginDevice>"""
    assert sets.read_set(_project(tmp_path, _midi(plugin))) == [
        {"name": "Soft keys", "track": "Keys", "device": label, "index": 0}
    ]


def test_branch_type_and_external_preset(tmp_path):
    plugin = """<PluginDevice>
      <SourceContext><Value><BranchSourceContext>
        <BranchDeviceId Value="device:vst3:instr:1234?n=Electric%20Keys"/>
      </BranchSourceContext></Value></SourceContext>
      <LastPresetRef><Value><FilePresetRef><FileRef>
        <RelativePath Value="User/Custom/音色.vstpreset"/>
      </FileRef></FilePresetRef></Value></LastPresetRef>
    </PluginDevice>"""
    effect = plugin.replace(":instr:", ":audiofx:")
    tracks = _midi(effect) + _midi(plugin)
    assert sets.read_set(_project(tmp_path, tracks)) == [
        {"name": "音色", "track": "Keys", "device": "Electric Keys", "index": 1}
    ]


def test_typed_instruments_without_labels_and_empty_tracks(tmp_path):
    assert sets.read_set(_project(tmp_path, _midi(""))) == []
    tracks = _midi("<InstrumentVector/>") + _midi("<Operator/>")
    rows = sets.read_set(_project(tmp_path, tracks))
    assert [row["name"] for row in rows] == ["Wavetable", "Operator"]


@pytest.mark.parametrize(
    "data",
    [
        "<Ableton>",
        "<Other/>",
        '<!DOCTYPE Ableton [<!ENTITY name "x">]><Ableton><LiveSet><Tracks/></LiveSet></Ableton>',
        "<Ableton>" * 150 + "</Ableton>" * 150,
    ],
)
def test_reject_invalid_xml(tmp_path, data):
    with pytest.raises(ValueError):
        sets.read_set(_write(tmp_path, data))


def test_reject_truncation_and_limit_expansion(tmp_path, monkeypatch):
    path = _project(tmp_path, " " * 4096)
    monkeypatch.setattr(sets, "_MAX_XML", 2048)
    with pytest.raises(ValueError, match="Decompressed"):
        sets.read_set(path)
    path = _project(tmp_path, "")
    path.write_bytes(path.read_bytes()[:-5])
    with pytest.raises(ValueError, match="Cannot read"):
        sets.read_set(path)
