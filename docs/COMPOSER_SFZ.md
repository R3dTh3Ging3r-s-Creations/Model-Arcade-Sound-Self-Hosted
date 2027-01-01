# Sampled instruments in Composer

The base sfizz bank plays 14 sampled patches on the same CPU path for browser and MCP requests. Each patch has a stable instrument ID. A project stores the ID and notes. The browser never supplies a sample path. MIDI exports use the nearest General MIDI program, so another player can sound different.

## Install on a self-hosted Studio

Run these commands from the checkout on Linux using Python 3.12, Git, CMake, Ninja and a C++ compiler. Choose a new directory on private storage outside the repository. The build and sample fetch need internet access once. Budget a few GB for build and Git intermediates. The installed bank took about 902 MiB in a test build. Rendering needs NumPy and the dependencies of Studio's mixer.

```sh
python3 -m scripts.provision_composer_sfz "$HOME/composer-sfz"
export SOUND_COMPOSER_SFZ="$HOME/composer-sfz"
python3 -c 'from studio.composer_sfz import available; print(available())'
```

Set the same absolute path in the Studio server environment before startup. Keep the directory writable only by the operator. No JACK server, GPU, web service or sample upload is needed. Unset the variable to omit the bank at next startup. Keep the original runtime for projects referencing these IDs.

The [installer](../scripts/provision_composer_sfz.py) verifies the [sfizz 1.2.3 source release](https://github.com/sfztools/sfizz/releases/tag/1.2.3) by SHA-256 and checks out selected files from pinned Git commits. It builds only the renderer. The [adapter](../studio/composer_sfz.py) runs a fresh instance for a track with private scratch files, a 30-second timeout and a minimal process environment. It rejects missing sample diagnostics even when sfizz exits successfully.

## Picking a part

| IDs | Playing notes |
| --- | --- |
| `fp_piano`, `vsco_piano` | Both upright pianos cover MIDI 21 to 108. The FreePats recording was louder at the same velocities. |
| `vsco_violins`, `vsco_pizzicato` | Violin section, MIDI 55 to 86. Choose the second patch for plucked attacks. |
| `vsco_violas`, `vsco_celli` | Viola section 48 to 86, cello section 36 to 77. The quartet's middle voices go below violin range. |
| `bigcat_cello`, `bigcat_plucked` | Bowed and plucked solo cello. Start at C2, MIDI 36. Higher keys include effects. |
| `vsco_perc` | Orchestral bass drum 36, snare tap 37, snare hit 38, gong scrape 42, gong hit 46, crash 49, cymbal stick 59. The map differs from a GM kit. |
| `fp_world` | MIDI 48 to 71. Try cajón 48, bongo 52, shaker 54, clap 59 or darbuka 69. |
| `fp_timpani` | MIDI 36 to 60. Check the pitch against sustained parts. The strongest partial at MIDI 43 measured about 103 Hz. |
| `fp_guitar`, `fp_finger`, `fp_picked` | Clean bridge pickup, finger bass and picked bass. Finger bass covers 26 to 45, picked bass 26 to 46. |

Notes outside a patch's mapping may be silent. Switching patches can require new mix levels. The server sends one instrument per MIDI file because the [sfizz CLI](https://github.com/sfztools/sfizz/blob/1.2.3/clients/sfizz_render.cpp) ignores program changes. It prints stereo 16-bit PCM. With `--use-eot` a delayed End of Track event alone lost the final rest in our test. Including a centered pitch bend at the requested end preserved that rest. The adapter trims block padding or adds silence to match the project clock.

## License review for a public release

Keep the installer and instrument IDs in source. Download separately and retain the upstream notices. A project license does not relicense imported recordings, a compiled renderer or its dependencies.

* [sfizz](https://github.com/sfztools/sfizz/blob/1.2.3/LICENSE) uses BSD-2-Clause. Preserve copyright, license and disclaimer when redistributing. Review the [dependency licenses](https://github.com/sfztools/sfizz/tree/1.2.3#dependencies-and-licenses) for any distributed binary. This test built the default decoder path with JACK disabled. The installer distributes no binary.
* [VS Chamber Orchestra CE](https://github.com/sgossner/VSCO-2-CE/tree/6dd651d55dde97fd4028699be9d4481f26917891) uses CC0 1.0. Use the SFZ branch. The archived default branch holds raw samples. Credit Versilian Studios, Sam Gossner, Simon Dalzell of Ivy Audio and Elan Hickler of Soundemote as requested in the [readme](https://github.com/sgossner/VSCO-2-CE/blob/master/Readme.txt).
* [Karoryfer and Bigcat cello](https://github.com/sfzinstruments/karoryfer-bigcat.cello/tree/6fd75fbfc1dbb3109bf26220ba1adea46188a18b) supplies CC0 samples and SFZ programs performed by Kamila Borowiak. The installer excludes the GUI, XML and Kontakt instruments with separately credited WIPS scripts.
* FreePats publishes the specific [upright KW](https://github.com/freepats/upright-piano-KW), [clean guitar FSBS](https://github.com/freepats/electric-guitar-FSBS-clean), [bass YR](https://github.com/freepats/electric-bass-YR), [timpani](https://github.com/freepats/timpani) and [world percussion](https://github.com/freepats/world-percussion) recordings and maps under CC0 1.0. The world percussion photograph has a separate CC BY 4.0 license. The installer omits pictures, demo tracks and unrelated files. Check every additional bank on its own.
* [Salamander Grand Piano v3](https://github.com/sfzinstruments/SalamanderGrandPiano/tree/3382bf9496bba2486f5ab0de55a264d1dfc38404) was tested separately. The [CC BY 3.0 license](https://creativecommons.org/licenses/by/3.0/) requires credit. A distribution should include the title, Alexander Holm, original recording link, remapping by kinwie, retuning by Markus Fiedler where applicable, supplied notices, license link and changes. Install it with the [extension installer](COMPOSER_INSTRUMENTS.md#provisioning) after the base bank.
