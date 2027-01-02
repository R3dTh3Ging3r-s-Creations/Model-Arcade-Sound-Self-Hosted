# Bellwater

[Watch Bellwater on YouTube · 4:24](https://youtu.be/qyRpSLv6H38)

Put on headphones and close your eyes for the first pass. Listen for three knocks on wood. Where are they coming from when you hear them again?

## Scene guide

| Jump to the scene | Listen for |
| --- | --- |
| [0:00 · The Landing](https://youtu.be/qyRpSLv6H38?t=0) | Footsteps leave the gravel for the hollow boards of the dock. The boat shifts against the wood. |
| [1:02 · Sounding Line](https://youtu.be/qyRpSLv6H38?t=62) | A splash, a creak, then drops falling off the blade. The pauses between strokes get longer. |
| [2:10 · The Drowned Bell](https://youtu.be/qyRpSLv6H38?t=130) | The surface disappears. Bubbles rise past you. At [2:48](https://youtu.be/qyRpSLv6H38?t=168) the toll is close enough to hear the metal ring. |
| [3:20 · An Empty Boat](https://youtu.be/qyRpSLv6H38?t=200) | Wings and birdsong bring back the open air. The piano picks up the harp’s opening phrase. Stay for the last few seconds. |

## How the scene was built

[Try one oar stroke in Composer](SOUNDSCAPE_GUIDE.md#build-one-believable-action) or call `soundscape_guide` from an MCP client.

Model Arcade Sound supplied generated effects, procedural Foley and sampled performances from [Composer](COMPOSER.md). The production also used PaulXStretch, custom acoustic synthesis and offline scripts for arrangement, spatial processing, mixing and mastering. Those extra tools and the production sessions are separate from the standard self-hosted install.

### Give the water and the wood separate takes

The first rowing prompt asked for a wooden boat crossing a lake. The splash and the squeak came back together, making it hard to change the rhythm or move the sound across the boat. The second pass narrowed the request to ten seconds of water.

> Kayak paddle dipping into water repeatedly. Close splashes and water dripping from a paddle.

The negative prompt excluded voices, birds, animals, music and creaking. Each selected stroke got its own oarlock, hull response and trailing drops. Varying the delay between them lets the boat keep moving after the blade leaves the water.

### Keep the bell recognizable at two distances

In the early mix, the wind masked the far bell. Lowering the rumble and bringing out the higher ringing tones made the strike easier to pick out. Compare [the first toll](https://youtu.be/qyRpSLv6H38?t=46) with [the underwater toll](https://youtu.be/qyRpSLv6H38?t=168). A sampled bell, a generated strike, synthesized bronze tones and a stretched decay give the two moments a common sound.

### Leave space for the score

The harp introduces D–A–E. Cello and horn slip between strokes, and the piano answers the harp on the return. Only eight of the 298 sounds placed on the timeline are music cues. Across four mixes, the edits included shortening a bird call and pulling back the clarinet so the return to the surface would still sound like a lake.

## Credits

- Alexander Holm’s [Salamander Grand Piano v3](https://archive.org/details/SalamanderGrandPianoV3) is licensed under [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/). Kinwie created the [SFZ map](https://github.com/sfzinstruments/SalamanderGrandPiano) and Markus Fiedler retuned it. Composer played the samples, which were filtered, reverberated and mixed for this score.
- VSCO 2 CE by Versilian Studios, Sam Gossner, Simon Dalzell of Ivy Audio and Elan Hickler of Soundemote. Kamila Borowiak performed the Karoryfer and Bigcat cello.
- The four scene illustrations were created with OpenAI image generation.
