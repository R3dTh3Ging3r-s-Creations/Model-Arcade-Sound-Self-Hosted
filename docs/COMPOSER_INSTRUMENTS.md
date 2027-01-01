# Composer instrument guide

In **Library → Instruments**, choose among [43 downloads](COMPOSER_SOURCES.md), including [four Iowa soloists](COMPOSER_IOWA.md). See [storage and access](COMPOSER_STORAGE.md) for quotas, destinations and MCP permissions.

The full set of preconfigured local banks offers **201 playable instruments** and a separate Library audio track. Each saved part names an instrument by ID. A musician and an MCP client on the same account see the same catalog and favorites. Use `composer_list` to find an instrument by name, category, tags, source or ID. Its suggested register and preview pitch are MIDI note numbers, with middle C at 60. Some percussion maps have gaps. Listen again after switching instruments since tone, level and key range vary.

| Source | Voices | Try these IDs |
| --- | ---: | --- |
| FluidR3 melodic programs 0–119 | 120 | `steel_guitar`, `distortion`, `sitar`, `koto`, `kalimba`, `shakuhachi`, `pizzicato` |
| FluidR3 kits | 8 | `drums`, `room_kit`, `power_kit`, `electronic_kit`, `kit_808`, `jazz_kit`, `brush_kit`, `orchestra_kit` |
| [Base sfizz bank](COMPOSER_SFZ.md#picking-a-part) | 14 | `fp_piano`, `fp_guitar`, `fp_finger`, `fp_world`, `bigcat_cello`, `vsco_violins` |
| VSCO 2 CE extension | 52 | `vsco_violin_vib`, `vsco_violin_spic`, `vsco_celli_trem`, `vsco_trumpet_harmon`, `vsco_flute_exp`, `vsco_timpani_roll` |
| Salamander Grand Piano v3 | 1 | `salamander` covers MIDI 21–108. Vary the velocity to hear the sampled dynamics. |
| Surge XT | 6 | `surge_lead`, `surge_pulse`, `surge_pad`, `surge_air`, `surge_bass`, `surge_pluck` |

## Choosing a sound

- Try the same MIDI 36 kick, 38 snare and 42 closed hi-hat on the eight kits. The [FreePats and VSCO percussion maps](COMPOSER_SFZ.md#picking-a-part) have different assignments.
- For a solo line over a section, use `vsco_violin_vib` over `vsco_violins`. The spiccato, pizzicato, tremolo and muted VSCO choices use different recordings. Split a phrase into two parts when it calls for two different maps.
- For a softer synth under the strings, try `surge_pad` at −12 dB. The [six voice settings](../scripts/composer/surge.py) drive the Surge XT Classic oscillator on every fresh render. The two pads use detuned unison. The pluck uses a decaying filter and amplitude envelope.
- A live key uses a short sample from a server-rendered monitor bank. The compact version is mono at 22.05 kHz and uses velocity scaling. A recorded part uses the full instrument at render time. Compare dynamics and long releases in the actual stereo render before exporting.
- [Audition an earlier version](COMPOSER.md#mix-compare-and-export) of a part against the current mix. To retain the exact sound outside Composer, print a WAV or stems. MIDI export approximates these instruments with GM programs and drum channel assignments. It cannot carry the SFZ map, virtual instrument or mixer effects.

## Provisioning

Set up [FluidSynth and a GM SoundFont](COMPOSER.md#sampled-playback) first. The [base sfizz installer](COMPOSER_SFZ.md#install-on-a-self-hosted-studio) supplies the single renderer for all 67 SFZ instruments. The extension and piano share that executable. Surge XT runs independently. There are no model weights or additional always-on services.

Use a private directory outside the checkout, owned by the operator and inaccessible to untrusted writers. From the checkout root, run the following in a shell that has access to the existing base bank. Select any subset of the three pack names for `install` and `verify`. The pinned installer was tested on Linux x86-64 with Git, Python 3.12, pip with `--python` support, venv, dpkg-deb and GNU tar. Internet access is needed for initial installation. Allow 5 GiB of temporary and installed storage in addition to the base runtime.

```sh
export SOUND_COMPOSER_SFZ="$HOME/composer-sfz"
export SOUND_COMPOSER_PACKS="$HOME/composer-instruments"
python3 -B -m scripts.provision_composer_packs "$SOUND_COMPOSER_PACKS" install vsco salamander surge
python3 -B -m scripts.provision_composer_packs "$SOUND_COMPOSER_PACKS" verify vsco salamander surge
python3 -B -m scripts.provision_composer_packs "$SOUND_COMPOSER_PACKS" list
python3 -B -m unittest discover -s tests -p 'test_composer_instruments.py' -v
```

The three packs used about 2.2 GiB in a test build. VSCO used 1.3 GiB for the additional maps and 1,540 samples, Salamander 716 MiB for its map and 641 samples, and Surge 224 MiB including a private host environment. The [installer](../scripts/provision_composer_packs.py) stages each pack separately, checks sample counts or binary and wheel hashes, writes a local receipt and publishes the verified directory by rename. Run `verify` after moving a pack. The receipt detects file changes since installation. Keep the operator directory and receipts private.

Set the same absolute paths for `SOUND_COMPOSER_FLUID`, `SOUND_COMPOSER_BANK`, `SOUND_COMPOSER_SFZ` and `SOUND_COMPOSER_PACKS` on every Sound process that renders scores. Restart those processes after changing these operator-managed packs. Marketplace installs take effect immediately. The restart refreshes the instrument list and clears cached dry audio. Refresh any cached browser previews for replaced sounds. Browser downloads and `composer_bank` fetch monitor audio only. Clients cannot install server executables, select plugin files or submit SFZ paths.

To take a pack out of service, preserve its files for older arrangements. Stop active renders and run the first command. Use the second to restore it later. Restart Sound after either change.

```sh
python3 -B -m scripts.provision_composer_packs "$SOUND_COMPOSER_PACKS" disable surge
python3 -B -m scripts.provision_composer_packs "$SOUND_COMPOSER_PACKS" enable surge
```

For permanent removal, use `remove surge` **while the pack is disabled**. The command refuses an active pack or a tree that differs from the receipt. Before removal, print any needed stems and retain backups. Scores keep their saved IDs, and parts can be edited or reassigned. A missing patch must be restored to reproduce the old sound.

## Source and credit

Keep sample audio, plugin binaries and downloaded packages outside the public source repository. Preserve the upstream notices in any separate distribution. The [catalog](../studio/composer_catalog.py) identifies each source. Check licensing again when replacing a bank or redistributing a runtime.

- The tested [FluidR3 GM notice](https://metadata.ftp-master.debian.org/changelogs/main/f/fluid-soundfont/fluid-soundfont_3.1-5.3_copyright) identifies the MIT license and credits Frank Wen, contributors and Toby Smithe. The catalog checks the local bank digest before assigning this attribution. An alternate bank requires its own license check and may have different kits.
- See the [base bank license review](COMPOSER_SFZ.md#license-review-for-a-public-release) for sfizz, FreePats and Bigcat. The [VSCO 2 CE extension](https://github.com/sgossner/VSCO-2-CE/tree/6dd651d55dde97fd4028699be9d4481f26917891) uses the same [CC0 library](https://github.com/sgossner/VSCO-2-CE/blob/master/LICENSE). Credits go to Versilian Studios, Sam Gossner, Simon Dalzell of Ivy Audio and Elan Hickler of Soundemote.
- **Piano credit** — [Salamander Grand Piano v3 by Alexander Holm](https://archive.org/details/SalamanderGrandPianoV3), [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/). [SFZ map by kinwie](https://github.com/sfzinstruments/SalamanderGrandPiano/tree/3382bf9496bba2486f5ab0de55a264d1dfc38404) with retuning by Markus Fiedler. Composer enables RAM preload and selects the played regions during rendering. Recordings are unchanged. Carry this credit, the source and license links and applicable change notices with releases using the piano. The installer also writes `Composer-Credit.txt`.
- The [Surge XT 1.4.2 release](https://github.com/surge-synthesizer/surge/releases/tag/v1.4.2) provides the Linux x64 VST3 instrument. The [Surge license](https://github.com/surge-synthesizer/surge/blob/v1.4.2/LICENSE) and [DawDreamer host license](https://dirt.design/DawDreamer/#license) are GPLv3. The optional pack extracts only the instrument and uses DawDreamer 0.9.0 and NumPy 1.26.4 in a private environment. The six voices use Composer settings without factory presets, wavetables or impulse responses. Review GPL source and notice requirements before distributing executables. No plugin binary ships with this source.
