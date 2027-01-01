# Four Iowa soloists

Search **Iowa** in the instrument library. Previewing a voice downloads one scale. Install it to play the full range, use the keyboard offline or print a part. The same IDs work through the Composer API and MCP. Changing a voice on a duplicate part lets you compare the same line without replacing the original.

| Voice | ID | MIDI notes | Scale files | Sampled attacks | Installed MiB |
| --- | --- | --- | ---: | ---: | ---: |
| [Cello](https://theremin.music.uiowa.edu/MIScello.html) | `iowa_cello` | 36–77 | 34 | 110 | 182.55 |
| [Violin](https://theremin.music.uiowa.edu/MISviolin.html) | `iowa_violin` | 55–92 | 31 | 103 | 218.20 |
| [Horn](https://theremin.music.uiowa.edu/MISFrenchhorn.html) | `iowa_horn` | 55–77 | 7 | 36 | 14.64 |
| [Oboe](https://theremin.music.uiowa.edu/MISoboe.html) | `iowa_oboe` | 58–92 | 12 | 54 | 30.19 |

## Playing the recordings

Play a note at velocity 40, 76 and 108 to hear three performances at different dynamics. Adjacent layers crossfade at velocities 47–70 and 84–106. Expression shapes a held note's level. The bow and breath tools can shape the larger phrase. The live keyboard samples five points on the velocity curve. The renderer uses the full curve and more pitch positions.

On cello and violin, repeat a note around middle C. Where two strings cover the same pitch and dynamic, the instrument alternates performances recorded on different strings. Outside the overlap it uses a single attack per dynamic. Some keys play a neighboring recording transposed to pitch. The lowest soft and medium horn notes use the C4 recording down to G3. Long sustains use crossfaded loops. Joined notes use phrasing and overlapping releases. The Iowa library supplies individual attacks, without recorded interval transitions.

For a firmer attack on the existing Bigcat cello, choose `marcato_bow` on the track or selected notes. In a print, Bigcat plays its own short bow over a sustained bow. This leaves earlier `marcato` and `slur` choices intact. Use an audio print to hear patch-specific details. General MIDI exports carry the nearest standard program.

## Recording permission and installation

Lawrence Fritts and the University of Iowa Electronic Music Studios publish [Musical Instrument Samples](https://theremin.music.uiowa.edu/MIS.html) for unrestricted use in projects, including software. Composer identifies this permission separately from the [39 CC0 voices](COMPOSER_SOURCES.md). The public repository contains URLs and measurements. It distributes no Iowa recordings.

The [manifest](../studio/composer_offers.py) pins 84 mono AIFF files totaling 467,050,778 bytes and the expected PCM WAV bytes. The [installer](../studio/composer_market.py) downloads the selected files directly from `theremin.music.uiowa.edu` over HTTPS, verifies the source bytes, converts the original 44.1 kHz 16-bit samples to WAV and checks the result before publishing an SFZ map and receipt. The map identifies each attack by its frame boundaries and applies pitch and level trims. Existing instruments retain their original maps.
